import tkinter as tk
from tkinter import filedialog, scrolledtext, messagebox, ttk
import threading
from pathlib import Path
import json
import time
from PIL import Image

# Importiere die NEUE robuste Logik
from stromzaehler_logik import RobusterStromzaehlerOCR, OCRErgebnis, Stromzaehler

class OcrApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Robuste Stromzähler OCR - Professional Edition")
        self.root.geometry("900x700")

        # Verwende die NEUE robuste OCR-Engine
        self.ocr_client = RobusterStromzaehlerOCR()
        self.image_path = None

        self._setup_gui()

    def _setup_gui(self):
        """Erweiterte GUI-Setup"""
        # Header
        header_frame = tk.Frame(self.root, bg="#2c3e50", height=60)
        header_frame.pack(fill=tk.X, padx=0, pady=0)
        header_frame.pack_propagate(False)
        
        title_label = tk.Label(
            header_frame, 
            text="🔋 Robuste Stromzähler OCR", 
            font=("Arial", 16, "bold"), 
            fg="white", 
            bg="#2c3e50"
        )
        title_label.pack(expand=True)

        # Hauptbereich
        main_frame = tk.Frame(self.root, padx=15, pady=15)
        main_frame.pack(fill=tk.BOTH, expand=True)

        # Datei-Auswahl
        file_frame = tk.Frame(main_frame)
        file_frame.pack(fill=tk.X, pady=(0, 10))

        self.select_button = tk.Button(
            file_frame, 
            text="📷 Bild auswählen", 
            command=self.select_image,
            bg="#3498db",
            fg="white",
            font=("Arial", 10, "bold"),
            relief=tk.FLAT,
            padx=20
        )
        self.select_button.pack(side=tk.LEFT, padx=(0, 10))

        self.file_label = tk.Label(
            file_frame, 
            text="Bitte ein Stromzähler-Bild auswählen...", 
            bg="#ecf0f1", 
            relief="ridge", 
            anchor="w", 
            padx=10,
            font=("Arial", 9)
        )
        self.file_label.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Analyse-Button
        self.analyze_button = tk.Button(
            main_frame, 
            text="🚀 Robuste Analyse starten", 
            command=self.start_analysis_thread, 
            state=tk.DISABLED, 
            font=("Arial", 12, "bold"),
            bg="#27ae60",
            fg="white",
            relief=tk.FLAT,
            pady=10
        )
        self.analyze_button.pack(pady=10, fill=tk.X)

        # Fortschrittsbereich
        progress_frame = tk.Frame(main_frame)
        progress_frame.pack(fill=tk.X, pady=(0, 10))

        self.progress_label = tk.Label(
            progress_frame, 
            text="Bereit für Analyse...", 
            font=("Arial", 9), 
            fg="#7f8c8d"
        )
        self.progress_label.pack(side=tk.LEFT)

        # Notebook für Ergebnisse
        self.notebook = ttk.Notebook(main_frame)
        self.notebook.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        # Tab 1: Hauptergebnisse
        self.results_frame = tk.Frame(self.notebook)
        self.notebook.add(self.results_frame, text="📊 Ergebnisse")

        self.result_text = scrolledtext.ScrolledText(
            self.results_frame, 
            wrap=tk.WORD, 
            state=tk.DISABLED, 
            font=("Consolas", 10),
            bg="#f8f9fa"
        )
        self.result_text.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        # Tab 2: Debug-Informationen
        self.debug_frame = tk.Frame(self.notebook)
        self.notebook.add(self.debug_frame, text="🔧 Debug")

        self.debug_text = scrolledtext.ScrolledText(
            self.debug_frame, 
            wrap=tk.WORD, 
            state=tk.DISABLED, 
            font=("Consolas", 9),
            bg="#f1f2f6"
        )
        self.debug_text.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        # Status-Bar
        self.status_label = tk.Label(
            self.root, 
            text="Bereit", 
            bd=1, 
            relief=tk.SUNKEN, 
            anchor=tk.W,
            bg="#bdc3c7",
            font=("Arial", 9)
        )
        self.status_label.pack(side=tk.BOTTOM, fill=tk.X)

    def select_image(self):
        """Erweiterte Bildauswahl mit Validierung"""
        supported_formats = [
            ("Alle Bildformate", "*.jpg;*.jpeg;*.png;*.bmp;*.tiff"),
            ("JPEG", "*.jpg;*.jpeg"),
            ("PNG", "*.png"),
            ("Alle Dateien", "*.*")
        ]
        
        path = filedialog.askopenfilename(
            title="Stromzähler-Bild auswählen",
            filetypes=supported_formats
        )
        
        if path:
            self.image_path = Path(path)
            self.file_label.config(text=f"✅ {self.image_path.name}")
            self.analyze_button.config(state=tk.NORMAL)
            self.status_label.config(text=f"Bild geladen: {self.image_path.name}")
            
            # Bildinfo anzeigen
            try:
                with Image.open(self.image_path) as img:
                    size_mb = self.image_path.stat().st_size / (1024*1024)
                    info = f"{img.size[0]}x{img.size[1]} • {size_mb:.1f}MB • {img.format}"
                    self.progress_label.config(text=f"Bildinfo: {info}")
            except Exception:
                self.progress_label.config(text="Bildinfo nicht verfügbar")

    def start_analysis_thread(self):
        """Startet robuste Analyse mit Fortschrittsanzeige"""
        if not self.image_path:
            messagebox.showwarning("Kein Bild", "Bitte wählen Sie zuerst ein Bild aus.")
            return

        self.analyze_button.config(state=tk.DISABLED, text="⏳ Analysiere...")
        self.progress_label.config(text="🔍 Starte robuste Multi-Methoden-Analyse...")
        
        # Ergebnisfelder leeren
        for text_widget in [self.result_text, self.debug_text]:
            text_widget.config(state=tk.NORMAL)
            text_widget.delete(1.0, tk.END)
            text_widget.config(state=tk.DISABLED)

        # Worker-Thread starten
        thread = threading.Thread(target=self.run_robust_analysis, daemon=True)
        thread.start()

    def run_robust_analysis(self):
        """Robuste Analyse mit Fortschritts-Updates"""
        progress_updates = [
            "🔍 Bildoptimierung und Varianten-Erstellung...",
            "📱 Barcode-Erkennung mit Multi-Approach...",
            "📝 Hybrid OCR (EasyOCR + Display-Fokus)...",
            "🤖 VLM-Validierung bei Bedarf...",
            "⚡ Ergebnisse kombinieren und validieren...",
            "✅ Analyse abgeschlossen!"
        ]
        
        try:
            for i, update in enumerate(progress_updates[:-1]):
                self.root.after(0, lambda msg=update: self.progress_label.config(text=msg))
                time.sleep(0.5)  # Simulate processing steps
            
            # Eigentliche Analyse
            ergebnis = self.ocr_client.analysiere_stromzaehler(self.image_path)
            
            self.root.after(0, lambda: self.progress_label.config(text=progress_updates[-1]))
            
        except Exception as e:
            # Robust fallback
            ergebnis = OCRErgebnis(
                stromzaehler=Stromzaehler(vertrauen=0.0),
                raw_text=f"Kritischer GUI-Fehler: {e}",
                debug_info={"gui_fehler": str(e)}
            )
        
        # Ergebnisse anzeigen
        self.root.after(0, self.display_robust_results, ergebnis)

    def display_robust_results(self, ergebnis: OCRErgebnis):
        """Erweiterte Ergebnisanzeige mit Debug-Informationen"""
        # Hauptergebnisse
        self.result_text.config(state=tk.NORMAL)
        self.result_text.delete(1.0, tk.END)
        
        sz = ergebnis.stromzaehler
        
        # Header mit Qualitätsbewertung
        qualität = "🟢 Hoch" if sz.vertrauen and sz.vertrauen > 0.8 else \
                  "🟡 Mittel" if sz.vertrauen and sz.vertrauen > 0.5 else "🔴 Niedrig"
        
        self.result_text.insert(tk.END, f"📊 ANALYSE-ERGEBNISSE (Qualität: {qualität})\n", "header")
        self.result_text.insert(tk.END, "="*50 + "\n\n")
        
        # Kritische Daten hervorheben
        critical_data = [
            ("🔢 Zählerstand:", f"{sz.zaehlerstand or 'NICHT ERKANNT'} {sz.einheit}"),
            ("🏷️ Zählernummer:", sz.zaehlernummer or "NICHT ERKANNT"),
            ("🏭 Hersteller:", sz.hersteller or "Nicht erkannt"),
            ("📱 Modell:", sz.modell or "Nicht erkannt"),
        ]
        
        for label, value in critical_data:
            style = "critical" if "NICHT ERKANNT" in str(value) else "normal"
            self.result_text.insert(tk.END, f"{label:<18} ", "label")
            self.result_text.insert(tk.END, f"{value}\n", style)
        
        # Zusätzliche Informationen
        if sz.barcode_inhalt:
            self.result_text.insert(tk.END, f"{'📊 Barcode:':<18} {sz.barcode_inhalt}\n")
        
        if sz.zusaetzliche_werte:
            self.result_text.insert(tk.END, f"{'📋 Weitere Daten:':<18} {sz.zusaetzliche_werte}\n")
        
        # Metadaten
        self.result_text.insert(tk.END, f"\n{'⏱️ Verarbeitungszeit:':<18} {ergebnis.verarbeitungszeit:.2f}s\n")
        self.result_text.insert(tk.END, f"{'🎯 Vertrauen:':<18} {sz.vertrauen:.2%}\n" if sz.vertrauen else "")
        self.result_text.insert(tk.END, f"{'🔧 Methode:':<18} {sz.erkennungsmethode or 'Standard'}\n")
        
        # JSON Export
        self.result_text.insert(tk.END, "\n\n💾 JSON EXPORT\n", "header")
        self.result_text.insert(tk.END, "="*30 + "\n\n")
        json_output = json.dumps(sz.model_dump(), indent=2, ensure_ascii=False)
        self.result_text.insert(tk.END, json_output, "code")
        
        # Styling
        self.result_text.tag_config("header", font=("Arial", 12, "bold"), foreground="#2c3e50")
        self.result_text.tag_config("label", font=("Arial", 10, "bold"))
        self.result_text.tag_config("critical", foreground="#e74c3c", font=("Arial", 10, "bold"))
        self.result_text.tag_config("normal", foreground="#27ae60")
        self.result_text.tag_config("code", font=("Consolas", 9), background="#f8f9fa")
        
        self.result_text.config(state=tk.DISABLED)
        
        # Debug-Informationen
        self.debug_text.config(state=tk.NORMAL)
        self.debug_text.delete(1.0, tk.END)
        
        self.debug_text.insert(tk.END, "🔧 DEBUG-INFORMATIONEN\n", "debug_header")
        self.debug_text.insert(tk.END, "="*40 + "\n\n")
        
        # Debug-Details
        debug_info = ergebnis.debug_info or {}
        
        debug_items = [
            ("Barcode erkannt:", "✅ Ja" if debug_info.get('barcode_erkannt') else "❌ Nein"),
            ("OCR Konfidenz:", f"{debug_info.get('ocr_confidence', 0):.2%}"),
            ("Erkennungsmethoden:", ", ".join(debug_info.get('erkennungsmethoden', []))),
            ("Bildinfo:", str(ergebnis.bildinfo)),
        ]
        
        for label, value in debug_items:
            self.debug_text.insert(tk.END, f"{label:<20} {value}\n")
        
        # Raw Text
        if ergebnis.raw_text:
            self.debug_text.insert(tk.END, f"\nROHER ERKANNTER TEXT:\n{'-'*30}\n")
            self.debug_text.insert(tk.END, ergebnis.raw_text[:1000])  # Erste 1000 Zeichen
            if len(ergebnis.raw_text) > 1000:
                self.debug_text.insert(tk.END, "\n... (gekürzt)")
        
        self.debug_text.tag_config("debug_header", font=("Arial", 11, "bold"), foreground="#8e44ad")
        self.debug_text.config(state=tk.DISABLED)
        
        # Status aktualisieren
        status_msg = f"✅ Analyse erfolgreich (Vertrauen: {sz.vertrauen:.1%})" if sz.vertrauen else "✅ Analyse abgeschlossen"
        self.status_label.config(text=status_msg)
        self.analyze_button.config(state=tk.NORMAL, text="🚀 Robuste Analyse starten")

if __name__ == "__main__":
    # Abhängigkeiten prüfen
    try:
        import easyocr
        print("✅ EasyOCR verfügbar")
    except ImportError:
        print("❌ EasyOCR nicht installiert. Installiere mit: pip install easyocr")
        messagebox.showerror("Abhängigkeit fehlt", 
                           "EasyOCR ist nicht installiert.\n\nInstalliere mit:\npip install easyocr opencv-python-headless")
        exit(1)
    
    # GUI starten
    root = tk.Tk()
    app = OcrApp(root)
    root.mainloop()