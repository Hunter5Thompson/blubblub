Robuster Stromzähler OCR Server
Ein intelligenter, robuster und skalierbarer FastAPI-Server zur optischen Zeichenerkennung (OCR) von Stromzählerfotos. Das System wurde für den Einsatz durch Service-Mitarbeiter entwickelt und ist für den Betrieb in einer Kubernetes-Umgebung optimiert.

Es kombiniert klassische Computer-Vision-Techniken mit modernen Vision Language Models (VLM), um eine maximale Erkennungsgenauigkeit zu erzielen.

✨ Hauptmerkmale
Hybride OCR-Engine: Intelligente Kombination aus EasyOCR für schnelle, lokale Texterkennung und einem Vision Language Model (VLM) wie Gemma für die Validierung, Korrektur und kontextbezogene Analyse.

Robuste Bildverarbeitung: Nutzt OpenCV für fortgeschrittene Bildoptimierung, einschließlich Kontrastanpassung (CLAHE), Rauschunterdrückung und automatischer Erkennung und Perspektivkorrektur des Zählerdisplays.

Parallele Verarbeitung: Führt Barcode-Scans, OCR und Bildanalyse gleichzeitig aus, um die Antwortzeiten zu minimieren.

Asynchrone Job-Verwaltung: Basiert auf FastAPI und verarbeitet Bild-Uploads als Hintergrund-Jobs. Der Status jedes Jobs kann über eine REST-API abgefragt werden.

Barcode-Erkennung: Integrierter, robuster Barcode-Scanner (pyzbar) zur schnellen und zuverlässigen Identifizierung der Zählernummer.

Kubernetes-Ready: Enthält Health-Check-Endpunkte (/health, /ready, /startup) und eine Lebenszyklusverwaltung für einen stabilen Betrieb in containerisierten Umgebungen.

Moderne API: Eine saubere, dokumentierte REST-API auf Basis von FastAPI und Pydantic.

Konfigurierbar: Die meisten Parameter, wie z. B. die Ollama-URL, maximale gleichzeitige Jobs und Timeouts, können einfach über Umgebungsvariablen gesteuert werden.

⚙️ Architektur & Funktionsweise
Der Server implementiert eine mehrstufige Analysepipeline, um die bestmöglichen Ergebnisse zu erzielen:

Bild-Upload: Ein Client lädt ein Bild über den /api/ocr/upload-Endpunkt hoch.

Job-Erstellung: Das System erstellt einen neuen Job mit einer eindeutigen job_id und startet die Verarbeitung im Hintergrund, sodass der Client sofort eine Antwort erhält.

Parallele Vorverarbeitung:

Thread 1 (Barcode): Versucht parallel, einen Barcode aus verschiedenen Bildvarianten zu lesen.

Thread 2 (Hybrid-OCR):

Erkennt und isoliert automatisch die Display-Region des Zählers.

Führt EasyOCR auf dem gesamten Bild und der isolierten Display-Region aus.

Extrahiert vorläufige Daten wie Zählerstand, Hersteller und Modell mithilfe von RegEx-Mustern und Heuristiken.

VLM-Validierung: Die aus den vorherigen Schritten extrahierten Daten werden zusammen mit dem Bild an ein Vision Language Model (z. B. Ollama mit Gemma) gesendet. Das VLM erhält einen spezifischen Prompt, um:

Die vorläufigen Daten zu validieren.

Falsch erkannte Werte zu korrigieren (z. B. eine Seriennummer, die fälschlicherweise als Zählerstand erkannt wurde).

Fehlende Informationen aus dem Bildkontext zu ergänzen.

Ergebniskonsolidierung: Die Ergebnisse aus Barcode, EasyOCR und VLM werden zu einem finalen Datensatz zusammengefügt. Dabei haben die VLM- und Barcode-Ergebnisse eine höhere Priorität.

Job-Abschluss: Das Endergebnis, die Verarbeitungszeit und ein Vertrauenswert werden im Job-Manager gespeichert.

Ergebnisabruf: Der Client kann den Status und das Ergebnis des Jobs jederzeit über den /api/ocr/job/{job_id}-Endpunkt abrufen.

📂 Projektstruktur
.
├── ./app/                     # Hauptanwendungsmodul
│   ├── ./app/main.py          # FastAPI-Anwendung, Endpunkte, Middleware
│   ├── ./app/config.py        # Laden und Verwalten der Konfiguration
│   ├── ./app/models/schemas.py# Pydantic-Modelle für API-Requests/Responses
│   └── ./app/services/        # Geschäftslogik-Services
│       └── ./app/services/job_manager.py # Verwaltung von OCR-Jobs
├── ./stromzaehler_logik.py    # Kernlogik der OCR-Pipeline
├── ./requirements.txt         # Python-Abhängigkeiten
├── ./templates/               # HTML-Templates für die Weboberfläche
└── ./static/                  # Statische CSS- und JS-Dateien