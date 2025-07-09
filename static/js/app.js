/**
 * Stromzähler OCR Server - Frontend JavaScript
 * Service-Mitarbeiter optimierte Funktionalität
 */

class OCRApp {
    constructor() {
        this.initializeElements();
        this.setupEventListeners();
        this.setupPeriodicUpdates();
        // loadServerStats entfernt - wird in init() aufgerufen
    }

    initializeElements() {
        this.fileInput = document.getElementById('fileInput');
        this.selectBtn = document.getElementById('selectBtn');
        this.uploadZone = document.getElementById('uploadZone');
        this.resultDiv = document.getElementById('result');
        this.serverStatsDiv = document.getElementById('serverStats');
        
        // Polling-Variablen
        this.currentJobId = null;
        this.pollInterval = null;
        this.maxAttempts = 60; // 2 Minuten bei 2s Intervall
        this.pollAttempts = 0;
    }

    setupEventListeners() {
        // File Input Events
        this.selectBtn.addEventListener('click', () => this.fileInput.click());
        this.fileInput.addEventListener('change', (e) => this.handleFileSelect(e));
        
        // Upload Zone Events
        this.uploadZone.addEventListener('click', () => this.fileInput.click());
        this.uploadZone.addEventListener('dragover', (e) => this.handleDragOver(e));
        this.uploadZone.addEventListener('dragleave', (e) => this.handleDragLeave(e));
        this.uploadZone.addEventListener('drop', (e) => this.handleDrop(e));
        
        // Keyboard Support
        this.uploadZone.addEventListener('keydown', (e) => this.handleKeyDown(e));
        
        // Window Events
        window.addEventListener('beforeunload', () => this.cleanup());
        window.addEventListener('online', () => this.handleOnline());
        window.addEventListener('offline', () => this.handleOffline());
    }

    setupPeriodicUpdates() {
        // Server Stats alle 30 Sekunden
        setInterval(() => this.loadServerStats(), 30000);
        
        // Heartbeat entfernt - pollJobStatus reicht aus
    }

    // === FILE HANDLING ===
    
    handleFileSelect(event) {
        const file = event.target.files[0];
        if (file) {
            this.processFile(file);
        }
    }

    handleDragOver(event) {
        event.preventDefault();
        this.uploadZone.classList.add('dragover');
    }

    handleDragLeave(event) {
        event.preventDefault();
        this.uploadZone.classList.remove('dragover');
    }

    handleDrop(event) {
        event.preventDefault();
        this.uploadZone.classList.remove('dragover');
        
        const files = event.dataTransfer.files;
        if (files.length > 0) {
            this.processFile(files[0]);
        }
    }

    handleKeyDown(event) {
        if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            this.fileInput.click();
        }
    }

    // === FILE PROCESSING ===
    
    async processFile(file) {
        // Validierungen
        const validation = this.validateFile(file);
        if (!validation.valid) {
            this.showError(validation.message);
            return;
        }

        // FormData erstellen
        const formData = new FormData();
        formData.append('file', file);

        // Loading-State anzeigen
        this.showLoading(file.name, file.size);

        try {
            // Upload durchführen
            const response = await this.uploadFile(formData);
            
            if (response.ok) {
                const data = await response.json();
                this.startJobPolling(data.job_id);
            } else {
                const errorData = await response.json();
                this.showError(errorData.error || errorData.detail || 'Upload-Fehler');
            }
        } catch (error) {
            this.showError(`Netzwerk-Fehler: ${error.message}`);
        }
    }

    validateFile(file) {
        const validTypes = ['image/jpeg', 'image/jpg', 'image/png', 'image/bmp', 'image/tiff'];
        const maxSize = 10 * 1024 * 1024; // 10MB

        if (!validTypes.includes(file.type)) {
            return {
                valid: false,
                message: 'Bitte wählen Sie eine gültige Bilddatei aus (JPG, PNG, BMP, TIFF).'
            };
        }

        if (file.size > maxSize) {
            return {
                valid: false,
                message: 'Datei ist zu groß. Maximum: 10MB'
            };
        }

        return { valid: true };
    }

    async uploadFile(formData) {
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 60000); // 60s timeout

        try {
            const response = await fetch('/api/ocr/upload', {
                method: 'POST',
                body: formData,
                signal: controller.signal
            });
            
            clearTimeout(timeoutId);
            return response;
        } catch (error) {
            clearTimeout(timeoutId);
            throw error;
        }
    }

    // === JOB POLLING ===
    
    startJobPolling(jobId) {
        this.currentJobId = jobId;
        this.pollAttempts = 0;
        this.pollJobStatus();
    }

    async pollJobStatus() {
        if (this.pollAttempts >= this.maxAttempts) {
            this.showError('Timeout: Analyse dauerte zu lange. Bitte versuchen Sie es erneut.');
            return;
        }

        try {
            const response = await fetch(`/api/ocr/job/${this.currentJobId}`);
            const job = await response.json();

            switch (job.status) {
                case 'completed':
                    this.showResult(job);
                    this.cleanup();
                    break;
                case 'failed':
                    this.showError(job.error_message || 'Analyse fehlgeschlagen');
                    this.cleanup();
                    break;
                case 'timeout':
                    this.showError('Analyse-Timeout erreicht. Bitte versuchen Sie es mit einem anderen Bild.');
                    this.cleanup();
                    break;
                default:
                    this.updateLoadingStatus(job.status);
                    this.pollAttempts++;
                    this.pollInterval = setTimeout(() => this.pollJobStatus(), 2000);
            }
        } catch (error) {
            this.showError(`Fehler beim Abrufen des Status: ${error.message}`);
            this.cleanup();
        }
    }

    cleanup() {
        if (this.pollInterval) {
            clearTimeout(this.pollInterval);
            this.pollInterval = null;
        }
        this.currentJobId = null;
        this.pollAttempts = 0;
        
        // Entferne Fortschrittsbalken falls vorhanden
        const progressBar = document.querySelector('.progress-bar');
        if (progressBar) {
            progressBar.remove();
        }
    }

    heartbeat() {
        if (this.currentJobId) {
            // Sende Heartbeat für aktive Jobs
            fetch(`/api/ocr/job/${this.currentJobId}`, { method: 'HEAD' })
                .catch(() => {
                    // Ignoriere Fehler bei Heartbeat
                });
        }
    }

    // === UI UPDATES ===
    
    showLoading(filename, fileSize) {
        const fileSizeMB = (fileSize / (1024 * 1024)).toFixed(1);
        
        this.resultDiv.style.display = 'block';
        this.resultDiv.className = 'result-container fade-in';
        this.resultDiv.innerHTML = `
            <div class="loading">
                <div class="spinner"></div>
                <h3>Analysiere ${filename}</h3>
                <p>Dateigröße: ${fileSizeMB} MB</p>
                <p>Dies kann bis zu 2 Minuten dauern</p>
                <p><small>Bitte Seite nicht schließen</small></p>
                <div class="progress-info">
                    <span id="statusText">Wird verarbeitet...</span>
                </div>
            </div>
        `;
        
        // Scroll to result
        this.resultDiv.scrollIntoView({ behavior: 'smooth' });
    }

    updateLoadingStatus(status) {
        const statusText = document.getElementById('statusText');
        if (statusText) {
            const statusMessages = {
                'pending': 'Warten auf Verarbeitung...',
                'processing': 'Analysiere Bild...',
                'queued': 'In Warteschlange...'
            };
            
            statusText.textContent = statusMessages[status] || 'Verarbeitung läuft...';
            
            // Finde den Füll-Container des Fortschrittsbalkens oder erstelle ihn neu
            let progressBarFill = document.querySelector('.progress-bar .fill');
            if (!progressBarFill) {
                const progressBar = this.createProgressBar();
                statusText.parentNode.appendChild(progressBar);
                progressBarFill = progressBar.querySelector('.fill');
            }
            
            // Aktualisiere immer die Breite des Füll-Containers
            const progressPercentage = Math.min((this.pollAttempts / this.maxAttempts) * 100, 95); // Bis max 95%
            progressBarFill.style.width = `${progressPercentage}%`;
        }
    }

    createProgressBar() {
        const progress = document.createElement('div');
        progress.className = 'progress-bar';
        progress.style.cssText = `
            width: 100%;
            height: 6px;
            background: #e0e0e0;
            border-radius: 3px;
            margin: 15px 0;
            overflow: hidden;
            box-shadow: inset 0 1px 3px rgba(0,0,0,0.1);
        `;
        
        const fill = document.createElement('div');
        fill.className = 'fill'; // Klasse für einfache Auswahl
        fill.style.cssText = `
            height: 100%;
            background: linear-gradient(90deg, #667eea, #764ba2);
            width: 0%;
            transition: width 0.5s ease-out;
            animation: pulse 1.5s infinite;
            border-radius: 3px;
        `;
        
        progress.appendChild(fill);
        return progress;
    }

    showResult(job) {
        const sz = job.stromzaehler || {};
        const confidence = sz.vertrauen ? sz.vertrauen * 100 : 0;
        
        const { confidenceClass, confidenceText } = this.getConfidenceInfo(confidence);
        
        this.resultDiv.className = 'result-container result-success fade-in';
        this.resultDiv.innerHTML = `
            <h3>✅ Analyse erfolgreich abgeschlossen</h3>
            
            ${this.createResultItem('🎯', 'Vertrauen', this.createConfidenceDisplay(confidence, confidenceClass, confidenceText))}
            ${this.createResultItem('⚡', 'Zählerstand', this.formatValue(sz.zaehlerstand, sz.einheit || 'kWh'))}
            ${this.createResultItem('🏷️', 'Zählernummer', this.formatValue(sz.zaehlernummer))}
            ${this.createResultItem('🏭', 'Hersteller', this.formatValue(sz.hersteller))}
            ${this.createResultItem('📱', 'Modell', this.formatValue(sz.modell))}
            ${this.createResultItem('⏱️', 'Verarbeitungszeit', this.formatTime(job.verarbeitungszeit))}
            ${this.createResultItem('🔧', 'Erkennungsmethode', this.formatValue(sz.erkennungsmethode, 'Standard'))}
            
            <div class="result-actions" style="margin-top: 20px; display: flex; gap: 10px; flex-wrap: wrap;">
                <button class="btn new-analysis-btn" style="flex: 1; min-width: 200px;">
                    Neues Foto analysieren
                </button>
                <button class="btn copy-btn" style="flex: 1; min-width: 150px;">
                    📋 Zählerstand kopieren
                </button>
                <button class="btn download-btn" style="flex: 1; min-width: 150px;">
                    💾 Ergebnis herunterladen
                </button>
            </div>
        `;
        
        // Event Listeners nach HTML-Erstellung hinzufügen
        this.resultDiv.querySelector('.new-analysis-btn').addEventListener('click', () => this.resetInterface());
        this.resultDiv.querySelector('.copy-btn').addEventListener('click', () => this.copyToClipboard(sz.zaehlerstand || 'N/A'));
        this.resultDiv.querySelector('.download-btn').addEventListener('click', () => this.downloadResult(job));
        
        // Animiere Confidence Bar
        setTimeout(() => {
            const confidenceFill = this.resultDiv.querySelector('.confidence-fill');
            if (confidenceFill) {
                confidenceFill.style.width = `${confidence}%`;
            }
        }, 100);
    }

    createResultItem(icon, label, value) {
        return `
            <div class="result-item">
                <div class="result-label" data-icon="${icon}">${label}:</div>
                <div class="result-value">${value}</div>
            </div>
        `;
    }

    createConfidenceDisplay(confidence, confidenceClass, confidenceText) {
        return `
            <div class="confidence-container">
                <div>${confidence.toFixed(1)}% (${confidenceText})</div>
                <div class="confidence-bar">
                    <div class="confidence-fill ${confidenceClass}" style="width: 0%;"></div>
                </div>
            </div>
        `;
    }

    // Entfernt: createResultActions - wird nicht mehr benötigt
    // Entfernt: heartbeat - redundant
    // Entfernt: enableAdvancedMode - nicht verwendet
    // Entfernt: debounce - nicht verwendet  
    // Entfernt: throttle - nicht verwendet

    formatValue(value, unit = '', fallback = 'Nicht erkannt') {
        if (!value) {
            return `<span class="error">${fallback}</span>`;
        }
        
        if (typeof value === 'number') {
            return `<span class="success">${value.toFixed(3)} ${unit}</span>`;
        }
        
        return `<span class="success">${value} ${unit}</span>`;
    }

    formatTime(seconds) {
        if (!seconds) return 'N/A';
        return `${seconds.toFixed(2)}s`;
    }

    getConfidenceInfo(confidence) {
        if (confidence > 80) {
            return { confidenceClass: 'confidence-high', confidenceText: 'Hoch' };
        } else if (confidence > 50) {
            return { confidenceClass: 'confidence-medium', confidenceText: 'Mittel' };
        } else {
            return { confidenceClass: 'confidence-low', confidenceText: 'Niedrig' };
        }
    }

    showError(message) {
        this.resultDiv.style.display = 'block';
        this.resultDiv.className = 'result-container result-error fade-in';
        this.resultDiv.innerHTML = `
            <h3>❌ Fehler bei der Analyse</h3>
            <p style="margin: 15px 0; font-size: 1.1em;">${message}</p>
            
            <div class="error-details">
                <h4>💡 Tipps für bessere Ergebnisse:</h4>
                <ul style="margin: 10px 0; padding-left: 20px; text-align: left;">
                    <li>Verwenden Sie eine gute Beleuchtung</li>
                    <li>Fotografieren Sie den Zähler frontal</li>
                    <li>Stellen Sie sicher, dass das Display scharf ist</li>
                    <li>Vermeiden Sie Reflexionen und Schatten</li>
                    <li>Halten Sie die Kamera ruhig</li>
                </ul>
            </div>
            
            <div class="error-actions" style="margin-top: 20px; display: flex; gap: 10px; flex-wrap: wrap;">
                <button class="btn error retry-btn" style="flex: 1; min-width: 150px;">
                    🔄 Erneut versuchen
                </button>
                <button class="btn report-btn" style="flex: 1; min-width: 150px;">
                    📞 Fehler melden
                </button>
            </div>
        `;
        
        // Event Listeners hinzufügen
        this.resultDiv.querySelector('.retry-btn').addEventListener('click', () => this.resetInterface());
        this.resultDiv.querySelector('.report-btn').addEventListener('click', () => this.reportError(message));
    }

    // === UTILITY FUNCTIONS ===
    
    resetInterface() {
        this.resultDiv.style.display = 'none';
        this.fileInput.value = '';
        this.uploadZone.classList.remove('dragover');
        this.cleanup();
        
        // Scroll zurück zum Upload
        this.uploadZone.scrollIntoView({ behavior: 'smooth' });
    }

    async copyToClipboard(text) {
        try {
            await navigator.clipboard.writeText(text);
            this.showNotification('📋 In Zwischenablage kopiert!', 'success');
        } catch (error) {
            // Fallback für ältere Browser
            this.fallbackCopyToClipboard(text);
        }
    }

    fallbackCopyToClipboard(text) {
        const textArea = document.createElement('textarea');
        textArea.value = text;
        textArea.style.position = 'fixed';
        textArea.style.left = '-999999px';
        textArea.style.top = '-999999px';
        document.body.appendChild(textArea);
        textArea.focus();
        textArea.select();
        
        try {
            document.execCommand('copy');
            this.showNotification('📋 In Zwischenablage kopiert!', 'success');
        } catch (error) {
            this.showNotification('❌ Kopieren fehlgeschlagen', 'error');
        }
        
        document.body.removeChild(textArea);
    }

    downloadResult(job) {
        // Speichere das komplette Job-Objekt als JSON
        const downloadData = {
            job_id: job.job_id,
            timestamp: new Date().toISOString(),
            filename: job.filename,
            status: job.status,
            verarbeitungszeit: job.verarbeitungszeit,
            stromzaehler: job.stromzaehler,
            created_at: job.created_at,
            completed_at: job.completed_at
        };
        
        const blob = new Blob([JSON.stringify(downloadData, null, 2)], {
            type: 'application/json'
        });
        
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `ocr_result_${job.job_id.substring(0, 8)}.json`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
        
        this.showNotification('💾 Ergebnis heruntergeladen!', 'success');
    }

    reportError(message) {
        const errorReport = {
            timestamp: new Date().toISOString(),
            userAgent: navigator.userAgent,
            url: window.location.href,
            error: message,
            jobId: this.currentJobId
        };
        
        // Hier könnte eine API-Anfrage an den Server gesendet werden
        console.error('Error Report:', errorReport);
        
        this.showNotification('📞 Fehler wurde gemeldet', 'info');
    }

    showNotification(message, type = 'info') {
        const notification = document.createElement('div');
        notification.className = `notification ${type}`;
        notification.style.cssText = `
            position: fixed;
            top: 20px;
            right: 20px;
            background: ${type === 'success' ? '#28a745' : type === 'error' ? '#dc3545' : '#17a2b8'};
            color: white;
            padding: 15px 20px;
            border-radius: 8px;
            box-shadow: 0 4px 12px rgba(0,0,0,0.15);
            z-index: 1000;
            animation: slideIn 0.3s ease;
            max-width: 300px;
        `;
        
        notification.innerHTML = `
            <div style="display: flex; align-items: center; gap: 10px;">
                <span>${message}</span>
                <button onclick="this.parentElement.parentElement.remove()" 
                        style="background: none; border: none; color: white; cursor: pointer; font-size: 18px;">×</button>
            </div>
        `;
        
        document.body.appendChild(notification);
        
        // Auto-remove nach 5 Sekunden
        setTimeout(() => {
            if (notification.parentElement) {
                notification.remove();
            }
        }, 5000);
    }

    // === SERVER STATS ===
    
    async loadServerStats() {
        try {
            const response = await fetch('/api/stats');
            if (response.ok) {
                const stats = await response.json();
                this.displayServerStats(stats);
            } else {
                this.serverStatsDiv.innerHTML = 'Server-Status: Nicht verfügbar';
            }
        } catch (error) {
            // Ignoriere Fehler bei Stats
            this.serverStatsDiv.innerHTML = 'Server-Status: Offline';
        }
    }

    displayServerStats(stats) {
        const successRate = stats.total_jobs > 0 ? 
            ((stats.completed_jobs / stats.total_jobs) * 100).toFixed(1) : 0;
        
        this.serverStatsDiv.innerHTML = `
            <div class="stats-container">
                <span>📊 Server-Status:</span>
                <span>${stats.completed_jobs} erfolgreich</span>
                <span>•</span>
                <span>${stats.failed_jobs} fehlgeschlagen</span>
                <span>•</span>
                <span>${successRate}% Erfolgsrate</span>
                <span>•</span>
                <span>⏱️ Ø ${stats.average_processing_time.toFixed(1)}s</span>
            </div>
        `;
    }

    // === NETWORK HANDLING ===
    
    handleOnline() {
        this.showNotification('🌐 Verbindung wiederhergestellt', 'success');
        this.loadServerStats();
    }

    handleOffline() {
        this.showNotification('📡 Keine Internetverbindung', 'error');
    }

// Entfernt: enableAdvancedMode, debounce, throttle - nicht verwendet

// === GLOBAL FUNCTIONS ===
    
    init() {
        // Prüfe Browser-Kompatibilität
        if (!this.checkCompatibility()) {
            this.showCompatibilityWarning();
            return;
        }
        
        // Lade initiale Daten
        this.loadServerStats();
        
        // Zeige Willkommensnachricht
        if (this.isFirstVisit()) {
            this.showWelcomeMessage();
        }
    }

    checkCompatibility() {
        const required = [
            'fetch',
            'Promise',
            'FormData',
            'FileReader'
        ];
        
        return required.every(feature => feature in window);
    }

    showCompatibilityWarning() {
        this.resultDiv.style.display = 'block';
        this.resultDiv.className = 'result-container result-error';
        this.resultDiv.innerHTML = `
            <h3>⚠️ Browser nicht unterstützt</h3>
            <p>Ihr Browser unterstützt nicht alle erforderlichen Funktionen.</p>
            <p>Bitte verwenden Sie einen aktuellen Browser wie Chrome, Firefox oder Safari.</p>
        `;
    }

    isFirstVisit() {
        return !localStorage.getItem('ocr_visited');
    }

    showWelcomeMessage() {
        localStorage.setItem('ocr_visited', 'true');
        
        setTimeout(() => {
            this.showNotification('👋 Willkommen beim OCR-Service!', 'info');
        }, 1000);
    }
}

// === GLOBAL FUNCTIONS ===

// Globale App-Instanz
let ocrApp;

// Globale Funktionen für Kompatibilität
function resetInterface() {
    if (ocrApp) {
        ocrApp.resetInterface();
    }
}

function copyToClipboard(text) {
    if (ocrApp) {
        ocrApp.copyToClipboard(text);
    }
}

function downloadResult(job) {
    if (ocrApp) {
        ocrApp.downloadResult(job);
    }
}

function reportError(message) {
    if (ocrApp) {
        ocrApp.reportError(message);
    }
}

// Initialisierung wenn DOM geladen
document.addEventListener('DOMContentLoaded', () => {
    ocrApp = new OCRApp();
    ocrApp.init();
});

// Service Worker Registration (optional - nur wenn vorhanden)
if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
        navigator.serviceWorker.register('/sw.js')
            .then(registration => {
                console.log('SW registered: ', registration);
            })
            .catch(registrationError => {
                console.log('SW registration failed (optional): ', registrationError);
                // Ignoriere Fehler - Service Worker ist optional
            });
    });
}

// === UTILITY FUNCTIONS ===

function formatFileSize(bytes) {
    if (bytes === 0) return '0 Bytes';
    
    const k = 1024;
    const sizes = ['Bytes', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
}

// Entfernt: debounce, throttle - nicht verwendet

// === ERROR HANDLING ===

window.addEventListener('error', (event) => {
    console.error('Global error:', event.error);
    
    if (ocrApp) {
        ocrApp.showNotification('❌ Ein unerwarteter Fehler ist aufgetreten', 'error');
    }
});

window.addEventListener('unhandledrejection', (event) => {
    console.error('Unhandled promise rejection:', event.reason);
    
    if (ocrApp) {
        ocrApp.showNotification('❌ Verbindungsfehler', 'error');
    }
});

// === PERFORMANCE MONITORING ===

if (window.performance) {
    window.addEventListener('load', () => {
        setTimeout(() => {
            const perfData = window.performance.getEntriesByType('navigation')[0];
            console.log('Page load time:', perfData.loadEventEnd - perfData.loadEventStart, 'ms');
        }, 0);
    });
}

// === EXPORT FÜR TESTING ===

if (typeof module !== 'undefined' && module.exports) {
    module.exports = { OCRApp };
}