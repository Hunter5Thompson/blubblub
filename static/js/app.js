/**
 * Stromzähler OCR Server - Frontend JavaScript
 * Service-Mitarbeiter optimierte Funktionalität
 */
document.addEventListener('DOMContentLoaded', () => {

    // === ELEMENTE AUSWÄHLEN ===
    const fileInput = document.getElementById('fileInput');
    const selectBtn = document.getElementById('selectBtn');
    const uploadZone = document.getElementById('uploadZone');
    const resultDiv = document.getElementById('result');
    const serverStatsDiv = document.getElementById('serverStats');
    const debugCheckbox = document.getElementById('debugCheckbox');

    let currentPollInterval = null;

    // === EVENT LISTENERS ===
    selectBtn.addEventListener('click', () => fileInput.click());
    
    uploadZone.addEventListener('click', (e) => {
        // Verhindern, dass der Klick auf die Checkbox oder das Label einen Datei-Dialog öffnet
        if (e.target.id !== 'debugCheckbox' && e.target.tagName !== 'LABEL') {
            fileInput.click();
        }
    });
    
    fileInput.addEventListener('change', handleFileSelect);

    uploadZone.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            fileInput.click();
        }
    });

    // Drag & Drop Events
    uploadZone.addEventListener('dragover', handleDragOver);
    uploadZone.addEventListener('dragleave', handleDragLeave);
    uploadZone.addEventListener('drop', handleDrop);

    // === FUNKTIONEN ===

    function handleDragOver(e) {
        e.preventDefault();
        uploadZone.classList.add('dragover');
    }

    function handleDragLeave(e) {
        e.preventDefault();
        uploadZone.classList.remove('dragover');
    }

    function handleDrop(e) {
        e.preventDefault();
        uploadZone.classList.remove('dragover');
        const files = e.dataTransfer.files;
        if (files.length > 0) {
            processFile(files[0]);
        }
    }

    function handleFileSelect(e) {
        const file = e.target.files[0];
        if (file) {
            processFile(file);
        }
    }

    async function processFile(file) {
        // Validierung
        const validTypes = ['image/jpeg', 'image/png', 'image/bmp', 'image/tiff'];
        if (!validTypes.includes(file.type)) {
            showError('Bitte eine gültige Bilddatei auswählen (JPG, PNG, BMP, TIFF).');
            return;
        }
        if (file.size > 10 * 1024 * 1024) { // 10MB
            showError('Datei ist zu groß. Das Maximum liegt bei 10MB.');
            return;
        }

        const formData = new FormData();
        formData.append('file', file);

        showLoading(file.name);
        
        // API-URL dynamisch erstellen
        let apiUrl = '/api/ocr/upload';
        if (debugCheckbox.checked) {
            apiUrl += '?debug=true';
        }

        try {
            const response = await fetch(apiUrl, {
                method: 'POST',
                body: formData
            });
            const data = await response.json();
            if (response.ok) {
                pollJobStatus(data.job_id);
            } else {
                showError(data.error || data.detail || 'Ein unbekannter Upload-Fehler ist aufgetreten.');
            }
        } catch (error) {
            showError('Netzwerk-Fehler: ' + error.message);
        }
    }
    
    function showLoading(filename) {
        resultDiv.style.display = 'block';
        resultDiv.innerHTML = `
            <h3>Analyse wird durchgeführt...</h3>
            <div class="spinner"></div>
            <p>Datei: <strong>${filename}</strong></p>
            <p><small>Dies kann einen Moment dauern. Bitte die Seite nicht schließen.</small></p>
        `;
        resultDiv.scrollIntoView({ behavior: 'smooth' });
    }

    async function pollJobStatus(jobId) {
        const maxAttempts = 60; // 2 Minuten bei 2s Intervall
        let attempts = 0;

        if (currentPollInterval) {
            clearInterval(currentPollInterval);
        }

        currentPollInterval = setInterval(async () => {
            if (attempts >= maxAttempts) {
                clearInterval(currentPollInterval);
                showError('Timeout: Die Analyse hat zu lange gedauert.');
                return;
            }

            try {
                const response = await fetch(`/api/ocr/job/${jobId}`);
                const job = await response.json();

                if (job.status === 'completed') {
                    clearInterval(currentPollInterval);
                    showResult(job);
                } else if (job.status === 'failed' || job.status === 'timeout') {
                    clearInterval(currentPollInterval);
                    showError(job.error_message || 'Analyse fehlgeschlagen.');
                }
            } catch (error) {
                clearInterval(currentPollInterval);
                showError('Fehler beim Abrufen des Job-Status.');
            }
            attempts++;
        }, 2000);
    }

    function showResult(job) {
        const sz = job.stromzaehler || {};
        const confidence = (sz.vertrauen || 0) * 100;
        
        const formatValue = (value, unit = '') => {
            if (value === null || typeof value === 'undefined') {
                return '<span class="error">Nicht erkannt</span>';
            }
             return `<span class="success">${value} ${unit}</span>`;
        };

        resultDiv.innerHTML = `
            <h3>✅ Analyse erfolgreich</h3>
            <div class="result-item">
                <div class="result-label">Zählerstand</div>
                <div class="result-value">${formatValue(sz.zaehlerstand, sz.einheit || 'kWh')}</div>
            </div>
            <div class="result-item">
                <div class="result-label">Zählernummer</div>
                <div class="result-value">${formatValue(sz.zaehlernummer)}</div>
            </div>
            <div class="result-item">
                <div class="result-label">Hersteller</div>
                <div class="result-value">${formatValue(sz.hersteller)}</div>
            </div>
             <div class="result-item">
                <div class="result-label">Vertrauen</div>
                <div class="result-value">${confidence.toFixed(1)}%</div>
            </div>
            <div class="result-item">
                <div class="result-label">Verarbeitungszeit</div>
                <div class="result-value">${job.verarbeitungszeit ? job.verarbeitungszeit.toFixed(2) + 's' : 'N/A'}</div>
            </div>
            <br>
            <button class="btn" onclick="location.reload()">Neue Analyse starten</button>
        `;
         resultDiv.scrollIntoView({ behavior: 'smooth' });
    }

    function showError(message) {
        resultDiv.style.display = 'block';
        resultDiv.innerHTML = `
            <h3>❌ Fehler bei der Analyse</h3>
            <p style="margin: 15px 0; font-size: 1.1em; color: #dc3545;">${message}</p>
            <h4>Tipps für bessere Ergebnisse:</h4>
            <ul style="margin: 10px 0; padding-left: 20px; text-align: left;">
                <li>Gute, gleichmäßige Beleuchtung sicherstellen</li>
                <li>Zähler frontal und ohne Reflexionen fotografieren</li>
                <li>Sicherstellen, dass das Bild scharf ist</li>
            </ul>
            <br>
            <button class="btn" onclick="location.reload()">Erneut versuchen</button>
        `;
         resultDiv.scrollIntoView({ behavior: 'smooth' });
    }

    async function loadServerStats() {
        try {
            const response = await fetch('/api/stats');
            if (response.ok) {
                const stats = await response.json();
                serverStatsDiv.innerHTML = `Erfolgreiche Scans: ${stats.completed_jobs} | Fehlgeschlagen: ${stats.failed_jobs}`;
            } else {
                 serverStatsDiv.textContent = 'Server-Status: Nicht verfügbar.';
            }
        } catch (error) {
            serverStatsDiv.textContent = 'Server-Status: Offline.';
        }
    }

    // Initiale Ladung der Server-Statistiken
    loadServerStats();
    setInterval(loadServerStats, 30000); // Alle 30 Sekunden aktualisieren
});
