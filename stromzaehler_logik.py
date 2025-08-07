# =============================================================================
# ROBUSTE STROMZÄHLER OCR LOGIK
# Ersetzt die ursprüngliche stromzaehler_logik.py
# =============================================================================

import requests
import json
import base64
from typing import Dict, Union, Optional, List, Any, Tuple
from pathlib import Path
from PIL import Image
import io
from pydantic import BaseModel, Field, field_validator, ConfigDict
import datetime as dt
import re
import cv2
import numpy as np
from pyzbar import pyzbar
import logging
import traceback
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor, Future
import time

# Fallback für EasyOCR (wird nur geladen wenn verfügbar)
try:
    import easyocr
    EASYOCR_AVAILABLE = True
except ImportError:
    EASYOCR_AVAILABLE = False
    print("⚠️ EasyOCR nicht verfügbar - nutze nur VLM-Modus")

# =============================================================================
# KONFIGURATION UND LOGGING
# =============================================================================

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# VERBESSERUNG: Singleton Pattern für den EasyOCR Reader, um Speicher zu sparen
_EASYOCR_READER = None

def get_easyocr_reader(languages: List[str], gpu: bool) -> Optional['easyocr.Reader']:
    """
    Initialisiert den EasyOCR Reader als Singleton oder gibt die existierende Instanz zurück.
    """
    global _EASYOCR_READER
    if not EASYOCR_AVAILABLE:
        return None
    if _EASYOCR_READER is None:
        logger.info(f"Initialisiere EasyOCR Reader (GPU: {gpu})...")
        _EASYOCR_READER = easyocr.Reader(languages, gpu=gpu)
    return _EASYOCR_READER

@dataclass
class OCRConfig:
    """Zentrale Konfiguration für OCR-Parameter"""
    # Bildverarbeitung
    max_image_size: Tuple[int, int] = (2048, 2048)
    # Wieder hinzugefügt für Kompatibilität mit main.py
    contrast_factor: float = 1.3
    brightness_factor: float = 1.1
    sharpen_factor: float = 1.2
    
    # Barcode-Erkennung
    barcode_timeout: float = 5.0
    barcode_preprocessing_steps: int = 3 # Wieder hinzugefügt
    
    # EasyOCR Konfiguration
    easyocr_languages: List[str] = ('de', 'en')
    easyocr_confidence_threshold: float = 0.3
    easyocr_gpu: bool = False
    
    # VLM Konfiguration
    vlm_model_name: str = "gemma3:27b-it-q8_0" # VERBESSERUNG: Konfigurierbares, großes Modell
    vlm_timeout: float = 150
    vlm_max_tokens: int = 1500
    vlm_temperature: float = 0.05

# =============================================================================
# ERWEITERTE BILDVERARBEITUNG
# =============================================================================

def four_point_transform(image: np.ndarray, pts: np.ndarray) -> np.ndarray:
    """
    Wendet eine 4-Punkt-Perspektivtransformation an, um eine Draufsicht zu erhalten.
    """
    rect = np.zeros((4, 2), dtype="float32")
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]
    diff = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diff)]
    rect[3] = pts[np.argmax(diff)]
    
    (tl, tr, br, bl) = rect
    widthA = np.sqrt(((br[0] - bl[0]) ** 2) + ((br[1] - bl[1]) ** 2))
    widthB = np.sqrt(((tr[0] - tl[0]) ** 2) + ((tr[1] - tl[1]) ** 2))
    maxWidth = max(int(widthA), int(widthB))
    
    heightA = np.sqrt(((tr[0] - br[0]) ** 2) + ((tr[1] - br[1]) ** 2))
    heightB = np.sqrt(((tl[0] - bl[0]) ** 2) + ((tl[1] - bl[1]) ** 2))
    maxHeight = max(int(heightA), int(heightB))
    
    dst = np.array([
        [0, 0],
        [maxWidth - 1, 0],
        [maxWidth - 1, maxHeight - 1],
        [0, maxHeight - 1]], dtype="float32")
    
    M = cv2.getPerspectiveTransform(rect, dst)
    warped = cv2.warpPerspective(image, M, (maxWidth, maxHeight))
    return warped

class BildOptimizer:
    """Optimiert Bilder für maximale OCR-Erkennungsrate"""
    
    @staticmethod
    def erstelle_varianten(image_path: Union[str, Path]) -> List[np.ndarray]:
        """Erstellt mehrere optimierte Bildvarianten für bessere Erkennung"""
        try:
            original = cv2.imread(str(image_path))
            if original is None: return []
            
            gray = cv2.cvtColor(original, cv2.COLOR_BGR2GRAY)
            
            # VERBESSERUNG: CLAHE für besseren Kontrast bei LED-Displays
            clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8,8))
            clahe_img = clahe.apply(gray)

            adaptive_thresh = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2)
            
            return [gray, clahe_img, adaptive_thresh]
            
        except Exception as e:
            logger.error(f"Bildoptimierung fehlgeschlagen: {e}", exc_info=True)
            return []

    @staticmethod
    def erkenne_display_region(image: np.ndarray, original_for_debug: Optional[np.ndarray] = None) -> Tuple[Optional[np.ndarray], Optional[np.ndarray]]:
        """
        Erkennt die Display-Region, korrigiert die Perspektive und gibt die ROI zurück.
        """
        debug_image = None
        if original_for_debug is not None:
            debug_image = cv2.cvtColor(original_for_debug, cv2.COLOR_GRAY2BGR) if len(original_for_debug.shape) == 2 else original_for_debug.copy()

        try:
            blurred = cv2.GaussianBlur(image, (5, 5), 0)
            edges = cv2.Canny(blurred, 50, 150)
            kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5,5))
            dilated = cv2.dilate(edges, kernel, iterations=1)
            eroded = cv2.erode(dilated, kernel, iterations=1)

            contours, _ = cv2.findContours(eroded, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if not contours: return None, debug_image

            contours = sorted(contours, key=cv2.contourArea, reverse=True)[:5]
            
            if debug_image is not None:
                cv2.drawContours(debug_image, contours, -1, (255, 0, 0), 1) 

            for contour in contours:
                epsilon = 0.02 * cv2.arcLength(contour, True)
                approx = cv2.approxPolyDP(contour, epsilon, True)
                
                if len(approx) == 4:
                    x, y, w, h = cv2.boundingRect(approx)
                    aspect_ratio = w / float(h)
                    
                    if 2.0 <= aspect_ratio <= 8.0 and w > image.shape[1] * 0.2 and h > image.shape[0] * 0.05:
                        if debug_image is not None:
                            cv2.drawContours(debug_image, [approx], -1, (0, 255, 0), 2)
                        
                        # VERBESSERUNG: Perspektiv-Korrektur anwenden
                        warped_roi = four_point_transform(image, approx.reshape(4, 2))
                        return warped_roi, debug_image
            
        except Exception as e:
            logger.error(f"Fehler bei der Display-Region-Erkennung: {e}", exc_info=True)
        
        return None, debug_image

# =============================================================================
# ROBUSTE BARCODE-ERKENNUNG
# =============================================================================

class RobusterBarcodeReader:
    """Multi-Approach Barcode Reader mit Fallback-Strategien"""
    
    def __init__(self, config: OCRConfig):
        self.config = config
    
    def lese_barcode_robust(self, image_path: Union[str, Path]) -> Optional[str]:
        """Robuste Barcode-Erkennung mit mehreren Ansätzen"""
        try:
            start_time = time.time()
            bildvarianten = BildOptimizer.erstelle_varianten(image_path)
            if not bildvarianten: return None

            with ThreadPoolExecutor(max_workers=len(bildvarianten)) as executor:
                futures = [executor.submit(self._versuche_barcode_erkennung, v) for v in bildvarianten]
                
                for future in futures:
                    if time.time() - start_time > self.config.barcode_timeout: break
                    try:
                        result = future.result(timeout=1.0)
                        if result:
                            logger.info(f"Barcode erkannt: {result}")
                            # VERBESSERUNG: Aktive Threads abbrechen
                            for f in futures: f.cancel()
                            return result
                    except Exception:
                        logger.debug("Barcode-Thread fehlgeschlagen/ohne Ergebnis.", exc_info=True)
                        continue
        except Exception as e:
            logger.error(f"Barcode-Erkennung fehlgeschlagen: {e}", exc_info=True)
        return None
    
    def _versuche_barcode_erkennung(self, image: np.ndarray) -> Optional[str]:
        """Einzelner Barcode-Erkennungsversuch"""
        try:
            barcodes = pyzbar.decode(image)
            if barcodes:
                beste_codes = sorted([b.data.decode('utf-8') for b in barcodes], key=len, reverse=True)
                for code in beste_codes:
                    if self._ist_gültiger_zähler_barcode(code): return code
                return beste_codes[0] if beste_codes else None
        except Exception:
            logger.debug("pyzbar.decode ist fehlgeschlagen.", exc_info=True)
        return None
    
    def _ist_gültiger_zähler_barcode(self, code: str) -> bool:
        """Validiert ob Barcode typisch für Stromzähler ist"""
        patterns = [r'^[A-Z0-9]{8,20}$', r'^\d{10,16}$', r'^[A-Z]{2,4}\d{6,12}$']
        return any(re.match(pattern, code) for pattern in patterns)

# =============================================================================
# ERWEITERTE OCR-LOGIK
# =============================================================================

_OBIS_RE = re.compile(
    r'(?P<obis>\d{1,2}\.\d{1,2}(?:\.\d{1,2})?)'
    r'[\s:()\[\]-]*'
    r'(?P<value>\d{1,7}[.,]?\d{0,3})'
    r'\s*(kWh|Wh)?',
    flags=re.IGNORECASE
)

class HybridOCR:
    """Kombiniert EasyOCR und VLM für maximale Erkennungsrate"""
    
    def __init__(self, config: OCRConfig):
        self.config = config
        self._easyocr_reader = get_easyocr_reader(
            config.easyocr_languages,
            config.easyocr_gpu
        )
    
    def extrahiere_text_hybrid(self, image_path: Union[str, Path], debug_dir: Optional[Path] = None) -> Dict[str, Any]:
        """Kombiniert EasyOCR und Bildoptimierung für beste Ergebnisse"""
        if not self._easyocr_reader:
            logger.warning("EasyOCR nicht verfügbar - nutze nur VLM-Modus")
            return {"raw_text": "", "confidence": 0.1}

        easyocr_results = self._easyocr_extraktion(image_path)
        display_results = self._display_fokussierte_extraktion(image_path, debug_dir=debug_dir)
        return self._kombiniere_ocr_ergebnisse(easyocr_results, display_results)
    
    def _easyocr_extraktion(self, image_path: Union[str, Path]) -> Dict[str, Any]:
        """EasyOCR Extraktion mit optimierten Parametern"""
        try:
            results = self._easyocr_reader.readtext(str(image_path), detail=1, paragraph=False)
            confident_texts = [text for _, text, conf in results if conf > self.config.easyocr_confidence_threshold]
            return {
                'raw_text': ' '.join(confident_texts),
                'zaehlerstand': self._extrahiere_zaehlerstand(confident_texts),
                'zaehlernummer': self._extrahiere_zaehlernummer(confident_texts),
                'hersteller': self._extrahiere_hersteller(confident_texts),
                'modell': self._extrahiere_modell(confident_texts),
                'confidence': sum(conf for _, _, conf in results) / len(results) if results else 0
            }
        except Exception as e:
            logger.error(f"EasyOCR Extraktion fehlgeschlagen: {e}", exc_info=True)
            return {}
    
    def _display_fokussierte_extraktion(self, image_path: Union[str, Path], debug_dir: Optional[Path] = None) -> Dict[str, Any]:
        """Fokussierte Extraktion aus Display-Region, jetzt mit Debug-Möglichkeit"""
        try:
            original_gray = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
            if original_gray is None: return {}
            
            display_region, debug_image = BildOptimizer.erkenne_display_region(original_gray, original_for_debug=original_gray)
            
            if debug_dir and debug_image is not None:
                cv2.imwrite(str(debug_dir / "01_display_detection.png"), debug_image)

            if display_region is not None:
                if debug_dir:
                    cv2.imwrite(str(debug_dir / "02_display_cropped.png"), display_region)
                results = self._easyocr_reader.readtext(display_region)
                display_texts = [text for _, text, conf in results if conf > 0.5]
                return {
                    'display_zaehlerstand': self._extrahiere_zaehlerstand(display_texts),
                    'display_raw': ' '.join(display_texts)
                }
        except Exception as e:
            logger.debug(f"Display-fokussierte Extraktion fehlgeschlagen: {e}", exc_info=True)
        return {}
    
    def _kombiniere_ocr_ergebnisse(self, easyocr_results: Dict, display_results: Dict) -> Dict[str, Any]:
        """Intelligente Kombination verschiedener OCR-Ergebnisse"""
        kombiniert = easyocr_results.copy()
        if display_results.get('display_zaehlerstand') is not None:
            kombiniert['zaehlerstand'] = display_results['display_zaehlerstand']
        if display_results.get('display_raw'):
            kombiniert['raw_text'] += f" DISPLAY: {display_results['display_raw']}"
        return kombiniert
    
    def _extrahiere_zaehlerstand(self, texts: List[str]) -> Optional[float]:
        """Extrahiert Zählerstand robust, indem es den OBIS-Code als Anker verwendet."""
        full_text = " ".join(texts)
        for match in _OBIS_RE.finditer(full_text):
            try:
                obis_code = match.group('obis')
                if obis_code.startswith('1.8') or obis_code.startswith('2.8'):
                    value_str = match.group('value').replace(',', '.')
                    value = float(value_str)
                    if 0 <= value < 10_000_000: return value
            except (ValueError, IndexError):
                continue
        
        logger.debug("Kein OBIS-konformer Zählerstand gefunden, versuche Fallback.")
        for text in texts:
            cleaned = re.sub(r"[^\d,.]", "", text)
            if re.match(r'^\d{4,8}', cleaned):
                try:
                    return float(cleaned.replace(',', '.'))
                except ValueError:
                    continue
        return None
    
    def _extrahiere_zaehlernummer(self, texts: List[str]) -> Optional[str]:
        """Erweiterte Zählernummer-Extraktion"""
        all_text = ' '.join(texts)
        modern_match = re.search(r'\b(1[A-Z]{2,3}[A-Z0-9]{5,20})\b', all_text)
        if modern_match: return modern_match.group(1)

        patterns = [r'(\d{2}\s\d{2}\s\d{2}\s\d{2}\s\d{2}\s\d{2})', r'(\d{9,16})', r'([A-Z0-9]{8,20})']
        for pattern in patterns:
            for match in re.findall(pattern, all_text):
                if not re.match(r'^(19|20)\d{2}$', match) and len(match) > 7:
                    return match.replace(" ", "")
        return None
    
    def _extrahiere_hersteller(self, texts: List[str]) -> Optional[str]:
        """Hersteller-Erkennung"""
        bekannte = ["EMH", "Kamstrup", "Landis+Gyr", "Siemens", "Iskra", "EasyMeter", "Apator"]
        all_text = ' '.join(texts).upper()
        for hersteller in bekannte:
            if hersteller.upper() in all_text: return hersteller
        return None
    
    def _extrahiere_modell(self, texts: List[str]) -> Optional[str]:
        """Modell-Erkennung"""
        patterns = [r'([A-Z]{2,4}\d{2,4})', r'(ESY\d+)']
        for pattern in patterns:
            for match in re.findall(pattern, ' '.join(texts)): return match
        return None

# =============================================================================
# PYDANTIC MODELS (Erweitert)
# =============================================================================

class Stromzaehler(BaseModel):
    hersteller: Optional[str] = None
    modell: Optional[str] = None
    zaehlerstand: Optional[float] = Field(None, ge=0)
    zaehlernummer: Optional[str] = None
    barcode_inhalt: Optional[str] = None
    vertrauen: Optional[float] = Field(None, ge=0.0, le=1.0)
    erkennungsmethode: Optional[str] = None

    @field_validator('zaehlerstand', mode='before')
    @classmethod
    def parse_zaehlerstand(cls, v):
        if v is None: return None
        if isinstance(v, str):
            # VERBESSERUNG: Schweizer Format ' handhaben
            v = v.replace(',', '.').replace("'", "")
            numbers = re.findall(r'\d+\.?\d*', v)
            if numbers:
                try:
                    return float(max(numbers, key=len))
                except ValueError:
                    return None
        return float(v) if v is not None else None

    model_config = ConfigDict(extra='ignore', json_encoders={dt.datetime: lambda v: v.isoformat()})

class OCRErgebnis(BaseModel):
    stromzaehler: Stromzaehler
    raw_text: Optional[str] = None
    verarbeitungszeit: Optional[float] = None
    bildinfo: Optional[Dict[str, Any]] = Field(default_factory=dict)
    debug_info: Optional[Dict[str, Any]] = Field(default_factory=dict)

# =============================================================================
# HAUPTKLASSE - ROBUSTER STROMZÄHLER OCR
# =============================================================================

class RobusterStromzaehlerOCR:
    """Robuste Stromzähler OCR mit mehrstufiger Analyse und Validierung."""
    
    def __init__(self, base_url: str = "http://test.ollama.apps.gisamgmt.global", config: Optional[OCRConfig] = None):
        self.base_url = base_url.rstrip('/')
        self.session = requests.Session()
        self.session.headers.update({'Content-Type': 'application/json'})
        self.config = config or OCRConfig()
        self.barcode_reader = RobusterBarcodeReader(self.config)
        self.hybrid_ocr = HybridOCR(self.config)
        logger.info("Robuster StromzählerOCR initialisiert")
    
    def analysiere_stromzaehler(self, image_path: Union[str, Path], debug: bool = False) -> OCRErgebnis:
        """Hauptmethode für robuste Stromzähler-Analyse."""
        start_time = dt.datetime.now()
        image_path = Path(image_path)
        
        debug_dir = None
        if debug:
            timestamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            debug_dir = Path(f"debug_{image_path.stem}_{timestamp}")
            debug_dir.mkdir(exist_ok=True)
            logger.info(f"🐞 Debug-Modus aktiv. Bilder werden in '{debug_dir}' gespeichert.")
        
        try:
            logger.info(f"Starte Analyse von {image_path.name}")
            
            with ThreadPoolExecutor(max_workers=3) as executor:
                barcode_future = executor.submit(self.barcode_reader.lese_barcode_robust, image_path)
                ocr_future = executor.submit(self.hybrid_ocr.extrahiere_text_hybrid, image_path, debug_dir)
                bildinfo_future = executor.submit(self._sammle_bildinfo, image_path)
                
                barcode_data = barcode_future.result(timeout=self.config.barcode_timeout)
                ocr_data = ocr_future.result(timeout=20)
                bildinfo = bildinfo_future.result(timeout=2)
            
            extrahierte_daten = self._kombiniere_erkennungsergebnisse(ocr_data, barcode_data)
            
            logger.info("Führe obligatorische VLM-Validierung durch...")
            vlm_daten = self._vlm_validierung(image_path, extrahierte_daten)
            extrahierte_daten = self._kombiniere_mit_vlm(extrahierte_daten, vlm_daten)
            
            vertrauen = self._berechne_vertrauen(extrahierte_daten, ocr_data, barcode_data, bool(vlm_daten))
            extrahierte_daten['vertrauen'] = vertrauen
            extrahierte_daten['barcode_inhalt'] = barcode_data
            extrahierte_daten['erkennungsmethode'] = self._bestimme_erkennungsmethode(ocr_data, barcode_data, bool(vlm_daten))
            
            stromzaehler = Stromzaehler(**extrahierte_daten)
            verarbeitungszeit = (dt.datetime.now() - start_time).total_seconds()
            
            debug_info = {
                'barcode_erkannt': barcode_data is not None,
                'ocr_confidence': ocr_data.get('confidence', 0),
                'vlm_ergebnis': vlm_daten
            }
            
            logger.info(f"Analyse abgeschlossen in {verarbeitungszeit:.2f}s mit Vertrauen {vertrauen:.2f}")
            
            return OCRErgebnis(
                stromzaehler=stromzaehler,
                raw_text=ocr_data.get('raw_text', ''),
                verarbeitungszeit=verarbeitungszeit,
                bildinfo=bildinfo,
                debug_info=debug_info
            )
            
        except Exception as e:
            logger.error(f"Kritischer Fehler bei Analyse: {e}", exc_info=True)
            return self._fallback_ergebnis(image_path, start_time, str(e))
    
    def _kombiniere_erkennungsergebnisse(self, ocr_data: Dict, barcode_data: Optional[str]) -> Dict[str, Any]:
        """Kombiniert OCR und Barcode-Ergebnisse, Barcode hat Priorität."""
        result = {
            'hersteller': ocr_data.get('hersteller'),
            'modell': ocr_data.get('modell'),
            'zaehlerstand': ocr_data.get('zaehlerstand'),
            'zaehlernummer': ocr_data.get('zaehlernummer'),
        }
        if barcode_data:
            result['zaehlernummer'] = barcode_data
        return {k: v for k, v in result.items() if v is not None}
    
    def _vlm_validierung(self, image_path: Path, bekannte_daten: Dict) -> Dict:
        """VLM-basierte Validierung und Ergänzung."""
        try:
            image_base64 = self._encode_image_to_base64(image_path)
            prompt = self._erstelle_vlm_prompt(bekannte_daten)
            
            payload = {
                "model": self.config.vlm_model_name,
                "messages": [{"role": "user", "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}}
                ]}],
                "max_tokens": self.config.vlm_max_tokens,
                "temperature": self.config.vlm_temperature
            }
            
            response = self.session.post(f"{self.base_url}/v1/chat/completions", json=payload, timeout=self.config.vlm_timeout)
            
            if response.status_code == 200:
                data = response.json()
                raw_response = data["choices"][0]["message"]["content"]
                json_str_match = re.search(r'\{.*\}', raw_response, re.DOTALL)
                if json_str_match:
                    return json.loads(json_str_match.group())
            return {}
        except Exception as e:
            logger.error(f"VLM-Validierung fehlgeschlagen: {e}", exc_info=True)
        return {}
    
    def _erstelle_vlm_prompt(self, bekannte_daten: Dict) -> str:
        """Erstellt einen hochspezifischen VLM-Prompt für präzise Ergebnisse."""
        bekannte_info = json.dumps(bekannte_daten, indent=2) if bekannte_daten else "Keine."
        return f"""
Du bist ein Experte für die Analyse von Stromzähler-Fotos. Deine Aufgabe ist es, die Daten von diesem Bild präzise zu extrahieren und zu validieren.

**Wichtige Regeln und was zu ignorieren ist:**
- Der Zählerstand befindet sich **ausschließlich** auf dem digitalen Display oder im Rollenzählwerk.
- **IGNORIERE** alle anderen Zahlen auf dem Typenschild. Dazu gehören: `Imp/kWh`, `V` (Volt), `A` (Ampere), `Hz`, `kW`, Herstellungsjahr (z.B. 2017), Seriennummern, die nicht die Zählernummer sind.
- Die OBIS-Kennzahl (z.B. `1.8.0`) ist ein Registercode und **NICHT** Teil des Zählerstands.

**Bereits durch eine erste OCR-Analyse erkannte Informationen (bitte validieren und ggf. korrigieren):**
```json
{bekannte_info}
```

**Antwortformat:**
Gib deine Antwort NUR als valides JSON-Objekt in einem Code-Block aus. Verwende `null`, wenn ein Wert definitiv nicht erkennbar ist.

```json
{{
  "hersteller": "...",
  "modell": "...",
  "zaehlerstand": null,
  "zaehlernummer": "...",
  "vertrauen": null
}}
```
"""
    
    def _kombiniere_mit_vlm(self, ocr_daten: Dict, vlm_daten: Dict) -> Dict:
        """Kombiniert OCR und VLM Ergebnisse. VLM-Ergebnisse haben Priorität."""
        result = ocr_daten.copy()
        for key in ['hersteller', 'modell', 'zaehlerstand', 'zaehlernummer']:
            if vlm_daten.get(key) is not None:
                result[key] = vlm_daten[key]
        return result
    
    def _berechne_vertrauen(self, daten: Dict, ocr_data: Dict, barcode_data: Optional[str], vlm_genutzt: bool) -> float:
        """Berechnet Vertrauenswert basierend auf verfügbaren Daten."""
        score = 0.0
        if daten.get('zaehlerstand') is not None: score += 0.4
        if daten.get('zaehlernummer'): score += 0.3
        if barcode_data: score += 0.2
        if daten.get('hersteller'): score += 0.1
        
        ocr_confidence = ocr_data.get('confidence', 0)
        score += min(ocr_confidence * 0.2, 0.2) # OCR-Anteil leicht reduziert
        
        # VERBESSERUNG: Vertrauensboost, wenn VLM erfolgreich war
        if vlm_genutzt:
            score += 0.15
        
        return min(score, 1.0)
    
    def _bestimme_erkennungsmethode(self, ocr_data: Dict, barcode_data: Optional[str], vlm_genutzt: bool) -> str:
        """Bestimmt die hauptsächlich verwendete Erkennungsmethode"""
        methoden = []
        if EASYOCR_AVAILABLE and ocr_data: methoden.append("EasyOCR")
        if barcode_data: methoden.append("Barcode")
        if vlm_genutzt: methoden.append("VLM-Validation")
        return " + ".join(methoden) if methoden else "Unbekannt"
    
    def _sammle_bildinfo(self, image_path: Path) -> Dict[str, Any]:
        """Sammelt Metadaten zum Bild"""
        try:
            with Image.open(image_path) as img:
                return {
                    "groesse": f"{img.size[0]}x{img.size[1]}",
                    "format": img.format,
                    "dateigröße_mb": round(image_path.stat().st_size / (1024*1024), 2),
                    "farbmodus": img.mode
                }
        except Exception: return {}
    
    def _encode_image_to_base64(self, image_path: Path, max_size: tuple = (1024, 1024)) -> str:
        """Optimierte Bildkodierung für VLM"""
        try:
            with Image.open(image_path) as img:
                if img.mode != 'RGB': img = img.convert('RGB')
                if max(img.size) > max(max_size): img.thumbnail(max_size, Image.Resampling.LANCZOS)
                buffer = io.BytesIO()
                img.save(buffer, format='JPEG', quality=90, optimize=True)
                return base64.b64encode(buffer.getvalue()).decode('utf-8')
        except Exception as e:
            raise ValueError(f"Bild-Kodierung fehlgeschlagen: {e}")
    
    def _fallback_ergebnis(self, image_path: Path, start_time: dt.datetime, error_msg: str) -> OCRErgebnis:
        """Erstellt Fallback-Ergebnis bei kritischen Fehlern"""
        return OCRErgebnis(
            stromzaehler=Stromzaehler(vertrauen=0.0),
            raw_text=f"Kritischer Fehler: {error_msg}",
            verarbeitungszeit=(dt.datetime.now() - start_time).total_seconds(),
            bildinfo={"fehler": error_msg},
            debug_info={"status": "fallback", "fehler": error_msg}
        )

# =============================================================================
# KOMPATIBILITÄTS-KLASSE FÜR ALTE GUI
# =============================================================================

class StromzaehlerOCR(RobusterStromzaehlerOCR):
    """Kompatibilitäts-Wrapper für die alte GUI."""
    def __init__(self, base_url: str = "http://test.ollama.apps.gisamgmt.global"):
        super().__init__(base_url)
        print("✅ Verwende robuste OCR-Engine mit EasyOCR-Integration")

def lese_barcode_aus_bild(image_path: Union[str, Path]) -> Optional[str]:
    """Legacy-Funktion für Kompatibilität."""
    config = OCRConfig()
    reader = RobusterBarcodeReader(config)
    return reader.lese_barcode_robust(image_path)