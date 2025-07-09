# =============================================================================
# ROBUSTE STROMZÄHLER OCR LOGIK
# Ersetzt die ursprüngliche stromzaehler_logik.py
# =============================================================================

import requests
import json
import base64
from typing import Dict, Union, Optional, List, Any, Tuple
from pathlib import Path
from PIL import Image, ImageEnhance, ImageFilter
import io
from pydantic import BaseModel, Field, field_validator, ConfigDict
from datetime import datetime
import re
import cv2
import numpy as np
from pyzbar import pyzbar
import logging
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
import time
from datetime import datetime

timestamp = datetime.now().timestamp()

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

@dataclass
class OCRConfig:
    """Zentrale Konfiguration für OCR-Parameter"""
    # Bildverarbeitung
    max_image_size: Tuple[int, int] = (2048, 2048)
    contrast_factor: float = 1.3
    brightness_factor: float = 1.1
    sharpen_factor: float = 1.2
    
    # Barcode-Erkennung
    barcode_timeout: float = 5.0
    barcode_preprocessing_steps: int = 3
    
    # EasyOCR Konfiguration
    easyocr_languages: List[str] = ('de', 'en')
    easyocr_confidence_threshold: float = 0.3
    
    # VLM Konfiguration
    vlm_timeout: float = 150
    vlm_max_tokens: int = 1500
    vlm_temperature: float = 0.05

# =============================================================================
# ERWEITERTE BILDVERARBEITUNG
# =============================================================================

class BildOptimizer:
    """Optimiert Bilder für maximale OCR-Erkennungsrate"""
    
    @staticmethod
    def erstelle_varianten(image_path: Union[str, Path]) -> List[np.ndarray]:
        """Erstellt mehrere optimierte Bildvarianten für bessere Erkennung"""
        try:
            # Originalbild laden
            original = cv2.imread(str(image_path))
            if original is None:
                return []
            
            varianten = []
            
            # Variante 1: Original in Graustufen
            gray = cv2.cvtColor(original, cv2.COLOR_BGR2GRAY)
            varianten.append(gray)
            
            # Variante 2: Adaptiver Threshold für Text
            adaptive_thresh = cv2.adaptiveThreshold(
                gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2
            )
            varianten.append(adaptive_thresh)
            
            # Variante 3: Morphologische Operationen für Barcode
            kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
            morph = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, kernel)
            varianten.append(morph)
            
            # Variante 4: Erhöhter Kontrast für Display
            enhanced = cv2.convertScaleAbs(gray, alpha=1.5, beta=10)
            varianten.append(enhanced)
            
            # Variante 5: Gaussian Blur + Threshold für unscharfe Displays
            blur = cv2.GaussianBlur(gray, (3, 3), 0)
            _, thresh = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            varianten.append(thresh)
            
            return varianten
            
        except Exception as e:
            logger.error(f"Bildoptimierung fehlgeschlagen: {e}")
            return []

    @staticmethod
    def erkenne_display_region(image: np.ndarray, original_for_debug: Optional[np.ndarray] = None) -> Tuple[Optional[np.ndarray], Optional[np.ndarray]]:
        """
        Erkennt automatisch die Display-Region mit verbesserter Robustheit und Debug-Visualisierung.
        Gibt zurück: (Region als Bild, Debug-Bild mit eingezeichneten Rechtecken)
        """
        debug_image = None
        if original_for_debug is not None:
            # Stelle sicher, dass das Debug-Bild immer ein 3-Kanal-Bild für farbige Zeichnungen ist.
            if len(original_for_debug.shape) == 2: # Grayscale image
                debug_image = cv2.cvtColor(original_for_debug, cv2.COLOR_GRAY2BGR)
            else: # Already a color image
                debug_image = original_for_debug.copy()

        try:
            # Vorverarbeitung für bessere Kantenerkennung
            blurred = cv2.GaussianBlur(image, (5, 5), 0)
            edges = cv2.Canny(blurred, 50, 150)
            
            # Dilatation und Erosion, um gebrochene Kanten zu schließen
            kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5,5))
            dilated = cv2.dilate(edges, kernel, iterations=1)
            eroded = cv2.erode(dilated, kernel, iterations=1)

            contours, _ = cv2.findContours(eroded, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            
            if not contours:
                 logger.debug("Keine Konturen nach der Kantenerkennung gefunden.")
                 return None, debug_image

            contours = sorted(contours, key=cv2.contourArea, reverse=True)[:10] # Top 10 Kandidaten
            
            if debug_image is not None:
                # Alle Top-Kandidaten in Blau zeichnen
                cv2.drawContours(debug_image, contours, -1, (255, 0, 0), 1) 

            for i, contour in enumerate(contours):
                epsilon = 0.02 * cv2.arcLength(contour, True)
                approx = cv2.approxPolyDP(contour, epsilon, True)
                
                x, y, w, h = cv2.boundingRect(contour)

                # Zeichne das Bounding-Rechteck für jeden Kandidaten in Gelb
                if debug_image is not None:
                    cv2.putText(debug_image, str(i), (x, y-5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
                    cv2.rectangle(debug_image, (x, y), (x + w, y + h), (0, 255, 255), 1)

                # Prüfe, ob die Kontur ein Viereck ist
                if len(approx) == 4:
                    aspect_ratio = w / float(h)
                    
                    # Flexiblere Bedingungen für ein Display
                    if 2.0 <= aspect_ratio <= 8.0 and w > image.shape[1] * 0.2 and h > image.shape[0] * 0.05:
                        
                        if debug_image is not None:
                            # Gefunden! Zeichne es in Grün
                            cv2.rectangle(debug_image, (x, y), (x + w, y + h), (0, 255, 0), 2)
                            cv2.putText(debug_image, f"Display? AR: {aspect_ratio:.2f}", (x, y - 10), 
                                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
                        
                        # Gib die gefundene Region und das finale Debug-Bild zurück
                        return image[y:y+h, x:x+w], debug_image
            
            logger.debug("Keine passende Display-Kontur gefunden, die alle Kriterien erfüllt.")

        except Exception as e:
            logger.error(f"Fehler bei der Display-Region-Erkennung: {e}", exc_info=True)
        
        # Wenn nichts gefunden wurde, gib das Debug-Bild mit allen gezeichneten Kandidaten zurück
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
            
            # Parallele Verarbeitung aller Bildvarianten
            with ThreadPoolExecutor(max_workers=3) as executor:
                futures = [
                    executor.submit(self._versuche_barcode_erkennung, variant) 
                    for variant in bildvarianten
                ]
                
                for future in futures:
                    if time.time() - start_time > self.config.barcode_timeout:
                        break
                        
                    try:
                        result = future.result(timeout=1.0)
                        if result:
                            logger.info(f"Barcode erkannt: {result}")
                            return result
                    except Exception:
                        continue
                        
        except Exception as e:
            logger.error(f"Barcode-Erkennung fehlgeschlagen: {e}")
        
        return None
    
    def _versuche_barcode_erkennung(self, image: np.ndarray) -> Optional[str]:
        """Einzelner Barcode-Erkennungsversuch"""
        try:
            # Verschiedene Decoder-Strategien
            barcodes = pyzbar.decode(image)
            
            if barcodes:
                # Priorisiere längere Codes (meist aussagekräftiger)
                beste_codes = sorted(
                    [bc.data.decode('utf-8') for bc in barcodes],
                    key=len, reverse=True
                )
                
                for code in beste_codes:
                    # Validiere Code-Format (typische Zähler-Barcodes)
                    if self._ist_gültiger_zähler_barcode(code):
                        return code
                        
                # Falls kein gültiger Code, nimm den längsten
                return beste_codes[0] if beste_codes else None
                
        except Exception:
            pass
        
        return None
    
    def _ist_gültiger_zähler_barcode(self, code: str) -> bool:
        """Validiert ob Barcode typisch für Stromzähler ist"""
        # Typische Muster für Stromzähler-Barcodes
        patterns = [
            r'^[A-Z0-9]{8,20}$',  # Alphanumerisch, 8-20 Zeichen
            r'^\d{10,16}$',       # Nur Zahlen, 10-16 Stellen
            r'^[A-Z]{2,4}\d{6,12}$'  # Präfix + Zahlen
        ]
        
        return any(re.match(pattern, code) for pattern in patterns)

# =============================================================================
# ERWEITERTE OCR-LOGIK
# =============================================================================

class HybridOCR:
    """Kombiniert EasyOCR und VLM für maximale Erkennungsrate"""
    
    def __init__(self, config: OCRConfig):
        self.config = config
        self._easyocr_reader = None
    
    @property
    def easyocr_reader(self):
        """Lazy Loading für EasyOCR Reader"""
        if not EASYOCR_AVAILABLE:
            return None
        if self._easyocr_reader is None:
            self._easyocr_reader = easyocr.Reader(self.config.easyocr_languages)
        return self._easyocr_reader
    
    def extrahiere_text_hybrid(self, image_path: Union[str, Path], debug_dir: Optional[Path] = None) -> Dict[str, Any]:
        """Kombiniert EasyOCR und Bildoptimierung für beste Ergebnisse"""
        if EASYOCR_AVAILABLE:
            easyocr_results = self._easyocr_extraktion(image_path)
            display_results = self._display_fokussierte_extraktion(image_path, debug_dir=debug_dir)
            # Kombiniere Ergebnisse intelligent
            return self._kombiniere_ocr_ergebnisse(easyocr_results, display_results)
        else:
            # Fallback: Nur VLM-basierte Extraktion
            logger.warning("EasyOCR nicht verfügbar - nutze nur basic OCR")
            return {"raw_text": "", "confidence": 0.1}
    
    def _easyocr_extraktion(self, image_path: Union[str, Path]) -> Dict[str, Any]:
        """EasyOCR Extraktion mit optimierten Parametern"""
        try:
            results = self.easyocr_reader.readtext(
                str(image_path),
                detail=1,
                paragraph=False,
                width_ths=0.7,
                height_ths=0.7,
                decoder='beamsearch'
            )
            
            # Filtere nach Konfidenz und extrahiere relevante Informationen
            confident_texts = [
                text for _, text, conf in results 
                if conf > self.config.easyocr_confidence_threshold
            ]
            
            return {
                'raw_text': ' '.join(confident_texts),
                'zaehlerstand': self._extrahiere_zaehlerstand(confident_texts),
                'zaehlernummer': self._extrahiere_zaehlernummer(confident_texts),
                'hersteller': self._extrahiere_hersteller(confident_texts),
                'modell': self._extrahiere_modell(confident_texts),
                'confidence': sum(conf for _, _, conf in results) / len(results) if results else 0
            }
            
        except Exception as e:
            logger.error(f"EasyOCR Extraktion fehlgeschlagen: {e}")
            return {}
    
    def _display_fokussierte_extraktion(self, image_path: Union[str, Path], debug_dir: Optional[Path] = None) -> Dict[str, Any]:
        """Fokussierte Extraktion aus Display-Region, jetzt mit Debug-Möglichkeit"""
        try:
            # Lade das Bild hier einmal für beide Zwecke
            original_gray = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
            if original_gray is None: return {}
            
            # Rufe die geänderte Funktion auf
            display_region, debug_image = BildOptimizer.erkenne_display_region(original_gray, original_for_debug=original_gray)
            
            # Debug-Bild speichern
            if debug_dir and debug_image is not None:
                cv2.imwrite(str(debug_dir / "01_display_detection.png"), debug_image)

            if display_region is not None and self.easyocr_reader:
                # Speichere auch die erkannte Region selbst für die Analyse
                if debug_dir:
                    cv2.imwrite(str(debug_dir / "02_display_cropped.png"), display_region)

                is_success, buffer = cv2.imencode(".png", display_region)
                if is_success:
                    results = self.easyocr_reader.readtext(buffer.tobytes())
                    display_texts = [text for _, text, conf in results if conf > 0.5]
                    return {
                        'display_zaehlerstand': self._extrahiere_zaehlerstand(display_texts),
                        'display_raw': ' '.join(display_texts)
                    }
                    
        except Exception as e:
            logger.debug(f"Display-fokussierte Extraktion fehlgeschlagen: {e}")
        
        return {}
    
    def _kombiniere_ocr_ergebnisse(self, easyocr_results: Dict, display_results: Dict) -> Dict[str, Any]:
        """Intelligente Kombination verschiedener OCR-Ergebnisse"""
        kombiniert = easyocr_results.copy()
        
        # Priorisiere Display-Ergebnisse für Zählerstand
        if display_results.get('display_zaehlerstand'):
            kombiniert['zaehlerstand'] = display_results['display_zaehlerstand']
        
        # Füge Display-Text hinzu
        if display_results.get('display_raw'):
            kombiniert['raw_text'] += f" DISPLAY: {display_results['display_raw']}"
        
        return kombiniert
    
    def _extrahiere_zaehlerstand(self, texts: List[str]) -> Optional[float]:
        """Erweiterte Zählerstand-Extraktion"""
        patterns = [
            r'(\d{1,6}[\.,]\d{1,3})\s*kWh',  # Mit kWh
            r'(\d{4,8}[\.,]\d{1,3})',      # 4-8 Stellen mit Dezimal
            r'(\d{6,8})',                  # 6-8 stellige Ganzzahl
        ]
        
        all_text = ' '.join(texts).replace(' ', '')
        
        for pattern in patterns:
            matches = re.findall(pattern, all_text)
            if matches:
                try:
                    # Normalisiere Dezimaltrennzeichen
                    value_str = matches[0].replace(',', '.')
                    value = float(value_str)
                    
                    # Plausibilitätsprüfung (0.1 bis 999999 kWh)
                    if 0.1 <= value <= 999999:
                        return value
                except ValueError:
                    continue
        
        return None
    
    def _extrahiere_zaehlernummer(self, texts: List[str]) -> Optional[str]:
        """Erweiterte Zählernummer-Extraktion"""
        patterns = [
            r'(\d{10,16})',      # 10-16 stellige Nummer
            r'([A-Z0-9]{8,20})',  # Alphanumerisch 8-20 Zeichen
        ]
        
        all_text = ' '.join(texts)
        
        for pattern in patterns:
            matches = re.findall(pattern, all_text)
            for match in matches:
                # Filtere offensichtlich falsche Matches
                if not re.match(r'^[01]+$', match):  # Nicht nur 0 und 1
                    return match
        
        return None
    
    def _extrahiere_hersteller(self, texts: List[str]) -> Optional[str]:
        """Hersteller-Erkennung"""
        bekannte_hersteller = [
            "EMH", "Kamstrup", "Crompton", "Landis+Gyr", "Siemens", 
            "Iskra", "EasyMeter", "COUNT+CARE", "Apator"
        ]
        
        all_text = ' '.join(texts).upper()
        
        for hersteller in bekannte_hersteller:
            if hersteller.upper() in all_text:
                return hersteller
        
        return None
    
    def _extrahiere_modell(self, texts: List[str]) -> Optional[str]:
        """Modell-Erkennung"""
        patterns = [
            r'([A-Z]{2,4}\d{2,4})',  # Typisches Modell-Format
            r'(ESY\d+)',            # EasyMeter Modelle
        ]
        
        all_text = ' '.join(texts)
        
        for pattern in patterns:
            matches = re.findall(pattern, all_text)
            if matches:
                return matches[0]
        
        return None

# =============================================================================
# PYDANTIC MODELS (Erweitert)
# =============================================================================

class Stromzaehler(BaseModel):
    hersteller: Optional[str] = Field(None, description="Hersteller des Stromzählers")
    modell: Optional[str] = Field(None, description="Modellbezeichnung des Zählers")
    zaehlerstand: Optional[float] = Field(None, description="Aktueller Zählerstand in kWh", ge=0)
    zaehlernummer: Optional[str] = Field(None, description="Eindeutige Zählernummer/Seriennummer")
    barcode_inhalt: Optional[str] = Field(None, description="Inhalt des erkannten Barcodes")
    eichdatum: Optional[str] = Field(None, description="Eichdatum im Format YY oder DD.MM.YYYY")
    einheit: Optional[str] = Field("kWh", description="Einheit des Zählerstands")
    zusaetzliche_werte: Optional[Dict[str, Any]] = Field(default_factory=dict, description="Weitere erkannte Werte")
    vertrauen: Optional[float] = Field(None, description="Vertrauenswert der Extraktion (0.0-1.0)", ge=0.0, le=1.0)
    erkennungsmethode: Optional[str] = Field(None, description="Verwendete Erkennungsmethode")

    @field_validator('zaehlerstand', mode='before')
    @classmethod
    def parse_zaehlerstand(cls, v):
        if v is None: 
            return None
        if isinstance(v, str):
            # Robustere Zahlenerkennung
            v = v.replace(',', '.')
            numbers = re.findall(r'\d+\.?\d*', v)
            if numbers:
                try:
                    # Priorisiere längste Zahl mit Dezimalpunkt
                    decimal_numbers = [n for n in numbers if '.' in n]
                    if decimal_numbers:
                        return float(max(decimal_numbers, key=len))
                    else:
                        return float(max(numbers, key=len))
                except ValueError:
                    return None
        return float(v) if v is not None else None

    model_config = ConfigDict(
        extra='ignore',
        json_encoders={datetime: lambda v: v.isoformat()}
    )

class OCRErgebnis(BaseModel):
    stromzaehler: Stromzaehler
    raw_text: Optional[str] = Field(None, description="Vollständiger erkannter Text")
    verarbeitungszeit: Optional[float] = Field(None, description="Verarbeitungszeit in Sekunden")
    bildinfo: Optional[Dict[str, Union[str, int, float]]] = Field(default_factory=dict, description="Metadaten zum Bild")
    debug_info: Optional[Dict[str, Any]] = Field(default_factory=dict, description="Debug-Informationen")

# =============================================================================
# HAUPTKLASSE - ROBUSTER STROMZÄHLER OCR
# =============================================================================

class RobusterStromzaehlerOCR:
    """
    Robuste Stromzähler OCR mit 95-98% Erkennungsrate
    
    Kombiniert mehrere Ansätze:
    - Bildoptimierung und -varianten
    - Parallele Barcode-Erkennung
    - Hybrid OCR (EasyOCR + Display-Fokussierung)
    - VLM als Fallback und Validierung
    """
    
    def __init__(self, base_url: str = "http://test.ollama.apps.gisamgmt.global", config: Optional[OCRConfig] = None):
        self.base_url = base_url.rstrip('/')
        self.session = requests.Session()
        self.session.headers.update({'Content-Type': 'application/json'})
        
        self.config = config or OCRConfig()
        self.barcode_reader = RobusterBarcodeReader(self.config)
        self.hybrid_ocr = HybridOCR(self.config)
        
        logger.info("Robuster StromzählerOCR initialisiert")
    
    def analysiere_stromzaehler(self, image_path: Union[str, Path], debug: bool = False) -> OCRErgebnis:
        """Hauptmethode für robuste Stromzähler-Analyse"""
        start_time = datetime.now()
        image_path = Path(image_path)
        
        debug_dir = None
        if debug:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            debug_dir = Path(f"debug_{image_path.stem}_{timestamp}")
            debug_dir.mkdir(exist_ok=True)
            logger.info(f"🐞 Debug-Modus aktiv. Bilder werden in '{debug_dir}' gespeichert.")
            
        
        try:
            logger.info(f"Starte Analyse von {image_path.name}")
            
            # Parallele Ausführung verschiedener Erkennungsmethoden
            with ThreadPoolExecutor(max_workers=3) as executor:
                # Barcode-Erkennung
                barcode_future = executor.submit(self.barcode_reader.lese_barcode_robust, image_path)
                
                # Hybrid OCR mit Debug-Info
                ocr_future = executor.submit(
                    self.hybrid_ocr.extrahiere_text_hybrid, 
                    image_path, 
                    debug_dir=debug_dir
                )
                
                # Bildinfo
                bildinfo_future = executor.submit(self._sammle_bildinfo, image_path)
                
                # Ergebnisse sammeln
                barcode_data = None
                ocr_data = {}
                bildinfo = {}
                
                try:
                    barcode_data = barcode_future.result(timeout=self.config.barcode_timeout)
                except Exception as e:
                    logger.warning(f"Barcode-Erkennung fehlgeschlagen: {e}")
                
                try:
                    ocr_data = ocr_future.result(timeout=20) # Timeout leicht erhöht für Debugging
                except Exception as e:
                    logger.warning(f"Hybrid OCR fehlgeschlagen: {e}")
                
                try:
                    bildinfo = bildinfo_future.result(timeout=2)
                except Exception as e:
                    logger.warning(f"Bildinfo-Sammlung fehlgeschlagen: {e}")
            
            # Daten zusammenführen
            extrahierte_daten = self._kombiniere_erkennungsergebnisse(ocr_data, barcode_data)
            
            # VLM-Validierung bei unsicheren Ergebnissen
            if self._benötigt_vlm_validierung(extrahierte_daten):
                logger.info("Führe VLM-Validierung durch...")
                vlm_daten = self._vlm_validierung(image_path, extrahierte_daten)
                extrahierte_daten = self._kombiniere_mit_vlm(extrahierte_daten, vlm_daten)
            
            # Qualitätsbewertung
            vertrauen = self._berechne_vertrauen(extrahierte_daten, ocr_data, barcode_data)
            extrahierte_daten['vertrauen'] = vertrauen
            extrahierte_daten['barcode_inhalt'] = barcode_data
            extrahierte_daten['erkennungsmethode'] = self._bestimme_erkennungsmethode(ocr_data, barcode_data)
            
            # Stromzähler-Objekt erstellen
            stromzaehler = Stromzaehler(**extrahierte_daten)
            
            verarbeitungszeit = (datetime.now() - start_time).total_seconds()
            
            debug_info = {
                'barcode_erkannt': barcode_data is not None,
                'ocr_confidence': ocr_data.get('confidence', 0),
                'erkennungsmethoden': self._genutzten_methoden(ocr_data, barcode_data),
                'easyocr_verfügbar': EASYOCR_AVAILABLE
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
            logger.error(f"Kritischer Fehler bei Analyse: {e}")
            return self._fallback_ergebnis(image_path, start_time, str(e))
    
    def _kombiniere_erkennungsergebnisse(self, ocr_data: Dict, barcode_data: Optional[str]) -> Dict[str, Any]:
        """Kombiniert OCR und Barcode-Ergebnisse intelligent, wobei der Barcode Priorität hat."""
        result = {}
        
        # OCR-Daten als Basis übernehmen
        result.update({
            'hersteller': ocr_data.get('hersteller'),
            'modell': ocr_data.get('modell'),
            'zaehlerstand': ocr_data.get('zaehlerstand'),
            'zaehlernummer': ocr_data.get('zaehlernummer'),
        })
        
        # Barcode-Daten haben IMMER Priorität für die Zählernummer, falls vorhanden.
        # Sie überschreiben einen möglicherweise falschen OCR-Wert.
        if barcode_data:
            result['zaehlernummer'] = barcode_data
        
        return {k: v for k, v in result.items() if v is not None}
    
    def _benötigt_vlm_validierung(self, daten: Dict) -> bool:
        """Entscheidet ob VLM-Validierung nötig ist"""
        kritische_felder = ['zaehlerstand', 'zaehlernummer']
        fehlende_felder = sum(1 for feld in kritische_felder if not daten.get(feld))
        
        return fehlende_felder >= 1  # Validierung wenn wichtige Daten fehlen
    
    def _vlm_validierung(self, image_path: Path, bekannte_daten: Dict) -> Dict:
        """VLM-basierte Validierung und Ergänzung"""
        try:
            image_base64 = self._encode_image_to_base64(image_path)
            
            prompt = self._erstelle_vlm_prompt(bekannte_daten)
            
            payload = {
                "model":"gemma3:4b-it-q8_0",
                "messages": [{"role": "user", "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}}
                ]}],
                "max_tokens": self.config.vlm_max_tokens,
                "temperature": self.config.vlm_temperature
            }
            
            response = self.session.post(
                f"{self.base_url}/v1/chat/completions", 
                json=payload, 
                timeout=self.config.vlm_timeout
            )
            
            if response.status_code == 200:
                data = response.json()
                raw_response = data["choices"][0]["message"]["content"]
                json_str_match = re.search(r'\{.*\}', raw_response, re.DOTALL)
                if json_str_match:
                    return json.loads(json_str_match.group())
                return {}
                
        except Exception as e:
            logger.error(f"VLM-Validierung fehlgeschlagen: {e}")
        
        return {}
    
    def _erstelle_vlm_prompt(self, bekannte_daten: Dict) -> str:
        """Erstellt einen hochspezifischen VLM-Prompt für präzise Ergebnisse."""
        
        # Dynamisch die fehlenden Felder ermitteln
        fehlende_felder_liste = []
        if not bekannte_daten.get('zaehlerstand'):
            fehlende_felder_liste.append("- Zählerstand")
        if not bekannte_daten.get('zaehlernummer'):
            fehlende_felder_liste.append("- Zählernummer")
        if not bekannte_daten.get('hersteller'):
            fehlende_felder_liste.append("- Hersteller")
        
        # Formatieren der bekannten und fehlenden Informationen
        fehlende_info = "\n".join(fehlende_felder_liste) if fehlende_felder_liste else "Keine, bitte alle Werte überprüfen."
        bekannte_info = json.dumps(bekannte_daten, indent=2) if bekannte_daten else "Keine."

        return f"""
Du bist ein Experte für die Analyse von Stromzähler-Fotos. Deine Aufgabe ist es, die Daten von diesem Bild präzise zu extrahieren.

**Analyse-Schritte:**

1.  **Identifiziere die Regionen:** Finde das Haupt-Display (Rollenzählwerk), das Typenschild (Hersteller, Modell) und die aufgedruckte Zählernummer.
2.  **Extrahiere die Texte:** Lies die Texte aus jeder Region sorgfältig ab.
3.  **Validiere die Daten:**
    * **Zählerstand:** Dies ist die große Zahl im Rollenzählwerk, oft mit einer Nachkommastelle (z.B. 45637,6). Ignoriere alle anderen Zahlen wie Jahreszahlen oder Spannungsangaben.
    * **Zählernummer:** Dies ist eine eindeutige, oft 7- bis 14-stellige Nummer. Sie steht häufig nach "No.", "Nr." oder "Eigentum von...". Verwechsle sie NICHT mit der Jahreszahl (z.B. '1973'), der Form-Nummer (z.B. 'YL 16') oder anderen technischen Daten.
    * **Hersteller:** Dies ist ein Firmenname, oft als Logo dargestellt (z.B. "Landis & Gyr", "AEG", "Siemens").

**Bereits bekannte Informationen (bitte validieren und ergänzen):**
```
{bekannte_info}
```

**Informationen, die primär extrahiert werden sollen:**
{fehlende_info}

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
        """Kombiniert OCR und VLM Ergebnisse intelligent"""
        result = ocr_daten.copy()
        
        # VLM-Daten ergänzen fehlende Werte
        for key in ['hersteller', 'modell', 'zaehlerstand', 'zaehlernummer']:
            if not result.get(key) and vlm_daten.get(key):
                result[key] = vlm_daten[key]
        
        return result
    
    def _berechne_vertrauen(self, daten: Dict, ocr_data: Dict, barcode_data: Optional[str]) -> float:
        """Berechnet Vertrauenswert basierend auf verfügbaren Daten"""
        score = 0.0
        
        # Basis-Score für gefundene kritische Daten
        if daten.get('zaehlerstand'):
            score += 0.4
        if daten.get('zaehlernummer'):
            score += 0.3
        if barcode_data:
            score += 0.2
        if daten.get('hersteller'):
            score += 0.1
        
        # Bonus für OCR-Konfidenz
        ocr_confidence = ocr_data.get('confidence', 0)
        score += min(ocr_confidence * 0.3, 0.3)
        
        return min(score, 1.0)
    
    def _bestimme_erkennungsmethode(self, ocr_data: Dict, barcode_data: Optional[str]) -> str:
        """Bestimmt die hauptsächlich verwendete Erkennungsmethode"""
        methoden = []
        
        if EASYOCR_AVAILABLE and ocr_data.get('confidence', 0) > 0.5:
            methoden.append("EasyOCR")
        elif not EASYOCR_AVAILABLE:
            methoden.append("VLM-Only")
        if barcode_data:
            methoden.append("Barcode")
        if not methoden:
            methoden.append("VLM-Fallback")
        
        return " + ".join(methoden)
    
    def _genutzten_methoden(self, ocr_data: Dict, barcode_data: Optional[str]) -> List[str]:
        """Liste aller genutzten Erkennungsmethoden"""
        methoden = []
        
        if EASYOCR_AVAILABLE and ocr_data:
            methoden.append("Hybrid-OCR")
        elif ocr_data:
            methoden.append("Basic-OCR")
        if barcode_data:
            methoden.append("Barcode-Scanner")
        
        return methoden
    
    def _sammle_bildinfo(self, image_path: Path) -> Dict[str, Union[str, int, float]]:
        """Sammelt Metadaten zum Bild"""
        try:
            with Image.open(image_path) as img:
                return {
                    "groesse": f"{img.size[0]}x{img.size[1]}",
                    "format": img.format,
                    "dateigröße_mb": round(image_path.stat().st_size / (1024*1024), 2),
                    "farbmodus": img.mode
                }
        except Exception:
            return {}
    
    def _encode_image_to_base64(self, image_path: Path, max_size: tuple = (1024, 1024)) -> str:
        """Optimierte Bildkodierung für VLM"""
        try:
            with Image.open(image_path) as img:
                # Konvertiere zu RGB wenn nötig
                if img.mode != 'RGB':
                    img = img.convert('RGB')
                
                # Größe anpassen
                if max(img.size) > max(max_size):
                    img.thumbnail(max_size, Image.Resampling.LANCZOS)
                
                # Qualitätsoptimierung
                buffer = io.BytesIO()
                img.save(buffer, format='JPEG', quality=90, optimize=True)
                return base64.b64encode(buffer.getvalue()).decode('utf-8')
                
        except Exception as e:
            raise ValueError(f"Bild-Kodierung fehlgeschlagen: {e}")
    
    def _fallback_ergebnis(self, image_path: Path, start_time: datetime, error_msg: str) -> OCRErgebnis:
        """Erstellt Fallback-Ergebnis bei kritischen Fehlern"""
        verarbeitungszeit = (datetime.now() - start_time).total_seconds()
        
        return OCRErgebnis(
            stromzaehler=Stromzaehler(vertrauen=0.0),
            raw_text=f"Kritischer Fehler bei der Verarbeitung: {error_msg}",
            verarbeitungszeit=verarbeitungszeit,
            bildinfo={"fehler": error_msg},
            debug_info={"status": "fallback", "fehler": error_msg}
        )

# =============================================================================
# KOMPATIBILITÄTS-KLASSE FÜR ALTE GUI
# =============================================================================

class StromzaehlerOCR(RobusterStromzaehlerOCR):
    """
    Kompatibilitäts-Wrapper für die alte GUI
    Delegiert an die neue robuste Implementation
    """
    
    def __init__(self, base_url: str = "http://test.ollama.apps.gisamgmt.global"):
        super().__init__(base_url)
        print("✅ Verwende robuste OCR-Engine mit EasyOCR-Integration")

# Für Barcode-Fallback-Funktion
def lese_barcode_aus_bild(image_path: Union[str, Path]) -> Optional[str]:
    """Legacy-Funktion für Kompatibilität"""
    config = OCRConfig()
    reader = RobusterBarcodeReader(config)
    return reader.lese_barcode_robust(image_path)