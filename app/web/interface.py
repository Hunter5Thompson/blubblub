"""
Web Interface für Stromzähler OCR Server
Service-Mitarbeiter optimierte UI als separates Modul
"""

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pathlib import Path
import os

# Template-Verzeichnis
TEMPLATE_DIR = Path(__file__).parent.parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))

class WebInterface:
    """Zentrale Klasse für Web-Interface Management"""
    
    def __init__(self):
        self.templates = templates
        self.version = "2.0.0"
    
    def get_main_interface(self, request: Request = None) -> HTMLResponse:
        """Hauptinterface für Service-Mitarbeiter"""
        if request and templates:
            # Mit Jinja2 Template
            return templates.TemplateResponse("index.html", {
                "request": request,
                "version": self.version
            })
        else:
            # Fallback: Inline HTML
            return HTMLResponse(content=self._get_inline_html())
    
    def _get_inline_html(self) -> str:
        """Inline HTML für Fallback-Nutzung"""
        return """
        <!DOCTYPE html>
        <html>
        <head>
            <title>Stromzähler OCR</title>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <link rel="stylesheet" href="/static/css/styles.css">
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h1>🔋 Stromzähler OCR</h1>
                    <p>Professionelle Zählerstand-Erkennung</p>
                    <div class="version">Version {{ version }}</div>
                </div>
                
                <div class="upload-zone" id="uploadZone">
                    <div class="upload-icon">📷</div>
                    <h3>Stromzähler-Foto hochladen</h3>
                    <p>Bild hier ablegen oder klicken zum Auswählen</p>
                    <input type="file" id="fileInput" accept="image/*" style="display: none;">
                    <button class="btn primary" id="selectBtn">Foto auswählen</button>
                    <div class="file-info">
                        <p>Unterstützte Formate: JPG, PNG, BMP, TIFF</p>
                        <p>Maximale Dateigröße: 10MB</p>
                    </div>
                </div>
                
                <div id="result" class="result-container" style="display: none;"></div>
                
                <div class="footer">
                    <div class="stats" id="serverStats"></div>
                </div>
            </div>
            
            <script src="/static/js/app.js"></script>
        </body>
        </html>
        """.replace("{{ version }}", self.version)
    
    def get_admin_interface(self, request: Request = None) -> HTMLResponse:
        """Admin-Interface für Monitoring"""
        html_content = """
        <!DOCTYPE html>
        <html>
        <head>
            <title>OCR Server Admin</title>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <style>
                * { margin: 0; padding: 0; box-sizing: border-box; }
                body { 
                    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                    background: #f8f9fa;
                    color: #333;
                }
                .container { max-width: 1200px; margin: 0 auto; padding: 20px; }
                .header { 
                    background: #343a40; 
                    color: white; 
                    padding: 20px; 
                    border-radius: 8px; 
                    margin-bottom: 30px;
                }
                .stats-grid { 
                    display: grid; 
                    grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); 
                    gap: 20px; 
                    margin-bottom: 30px;
                }
                .stat-card { 
                    background: white; 
                    padding: 20px; 
                    border-radius: 8px; 
                    box-shadow: 0 2px 8px rgba(0,0,0,0.1);
                }
                .stat-value { 
                    font-size: 2em; 
                    font-weight: bold; 
                    color: #007bff;
                }
                .stat-label { 
                    color: #6c757d; 
                    font-size: 0.9em;
                }
                .jobs-table { 
                    background: white; 
                    border-radius: 8px; 
                    overflow: hidden;
                    box-shadow: 0 2px 8px rgba(0,0,0,0.1);
                }
                .table-header { 
                    background: #007bff; 
                    color: white; 
                    padding: 15px; 
                    font-weight: bold;
                }
                .job-row { 
                    padding: 15px; 
                    border-bottom: 1px solid #eee;
                    display: grid;
                    grid-template-columns: 1fr 1fr 1fr 1fr 1fr;
                    gap: 15px;
                    align-items: center;
                }
                .job-row:hover { background: #f8f9fa; }
                .status-badge { 
                    padding: 4px 8px; 
                    border-radius: 4px; 
                    font-size: 0.8em; 
                    font-weight: bold;
                }
                .status-pending { background: #fff3cd; color: #856404; }
                .status-processing { background: #cce5ff; color: #004085; }
                .status-completed { background: #d4edda; color: #155724; }
                .status-failed { background: #f8d7da; color: #721c24; }
                .refresh-btn { 
                    background: #007bff; 
                    color: white; 
                    border: none; 
                    padding: 10px 20px; 
                    border-radius: 4px; 
                    cursor: pointer;
                    margin-bottom: 20px;
                }
                .refresh-btn:hover { background: #0056b3; }
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h1>🔧 OCR Server Administration</h1>
                    <p>Server-Monitoring und Job-Verwaltung</p>
                </div>
                
                <button class="refresh-btn" onclick="loadData()">🔄 Aktualisieren</button>
                
                <div class="stats-grid" id="statsGrid">
                    <!-- Statistiken werden hier geladen -->
                </div>
                
                <div class="jobs-table">
                    <div class="table-header">
                        Aktuelle Jobs
                    </div>
                    <div id="jobsList">
                        <!-- Jobs werden hier geladen -->
                    </div>
                </div>
            </div>
            
            <script>
                async function loadData() {
                    try {
                        // Statistiken laden
                        const statsResponse = await fetch('/api/stats');
                        const stats = await statsResponse.json();
                        displayStats(stats);
                        
                        // Jobs laden
                        const jobsResponse = await fetch('/api/jobs?limit=50');
                        const jobs = await jobsResponse.json();
                        displayJobs(jobs);
                        
                    } catch (error) {
                        console.error('Fehler beim Laden der Daten:', error);
                    }
                }
                
                function displayStats(stats) {
                    const statsGrid = document.getElementById('statsGrid');
                    statsGrid.innerHTML = `
                        <div class="stat-card">
                            <div class="stat-value">${stats.total_jobs}</div>
                            <div class="stat-label">Gesamt Jobs</div>
                        </div>
                        <div class="stat-card">
                            <div class="stat-value">${stats.pending_jobs}</div>
                            <div class="stat-label">Wartend</div>
                        </div>
                        <div class="stat-card">
                            <div class="stat-value">${stats.processing_jobs}</div>
                            <div class="stat-label">In Bearbeitung</div>
                        </div>
                        <div class="stat-card">
                            <div class="stat-value">${stats.completed_jobs}</div>
                            <div class="stat-label">Abgeschlossen</div>
                        </div>
                        <div class="stat-card">
                            <div class="stat-value">${stats.failed_jobs}</div>
                            <div class="stat-label">Fehlgeschlagen</div>
                        </div>
                        <div class="stat-card">
                            <div class="stat-value">${stats.average_processing_time.toFixed(1)}s</div>
                            <div class="stat-label">Ø Verarbeitungszeit</div>
                        </div>
                    `;
                }
                
                function displayJobs(jobs) {
                    const jobsList = document.getElementById('jobsList');
                    
                    if (jobs.length === 0) {
                        jobsList.innerHTML = '<div style="padding: 20px; text-align: center; color: #6c757d;">Keine Jobs vorhanden</div>';
                        return;
                    }
                    
                    jobsList.innerHTML = jobs.map(job => `
                        <div class="job-row">
                            <div>
                                <strong>${job.filename}</strong><br>
                                <small>${job.job_id}</small>
                            </div>
                            <div>
                                <span class="status-badge status-${job.status}">${job.status}</span>
                            </div>
                            <div>
                                ${new Date(job.created_at).toLocaleString('de-DE')}
                            </div>
                            <div>
                                ${job.verarbeitungszeit ? job.verarbeitungszeit.toFixed(2) + 's' : '-'}
                            </div>
                            <div>
                                ${job.file_size_mb ? job.file_size_mb.toFixed(1) + 'MB' : '-'}
                            </div>
                        </div>
                    `).join('');
                }
                
                // Automatisches Laden alle 30 Sekunden
                setInterval(loadData, 30000);
                
                // Initial laden
                loadData();
            </script>
        </body>
        </html>
        """
        return HTMLResponse(content=html_content)
    
    def get_api_docs_interface(self) -> HTMLResponse:
        """Einfache API-Dokumentation"""
        html_content = """
        <!DOCTYPE html>
        <html>
        <head>
            <title>OCR Server API Docs</title>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <style>
                body { 
                    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                    max-width: 800px; 
                    margin: 0 auto; 
                    padding: 20px;
                    line-height: 1.6;
                }
                .header { 
                    background: #2c3e50; 
                    color: white; 
                    padding: 30px; 
                    border-radius: 8px; 
                    margin-bottom: 30px;
                }
                .endpoint { 
                    background: #f8f9fa; 
                    padding: 20px; 
                    border-radius: 8px; 
                    margin: 20px 0;
                    border-left: 4px solid #007bff;
                }
                .method { 
                    background: #007bff; 
                    color: white; 
                    padding: 4px 8px; 
                    border-radius: 4px; 
                    font-size: 0.8em;
                    font-weight: bold;
                }
                .method.post { background: #28a745; }
                .method.get { background: #007bff; }
                code { 
                    background: #e9ecef; 
                    padding: 2px 4px; 
                    border-radius: 3px;
                    font-family: 'Courier New', monospace;
                }
                pre { 
                    background: #f8f9fa; 
                    padding: 15px; 
                    border-radius: 4px; 
                    overflow-x: auto;
                }
            </style>
        </head>
        <body>
            <div class="header">
                <h1>📡 OCR Server API</h1>
                <p>RESTful API für Stromzähler-Erkennung</p>
            </div>
            
            <div class="endpoint">
                <h3><span class="method post">POST</span> /api/ocr/upload</h3>
                <p>Lädt ein Stromzähler-Bild für OCR-Analyse hoch</p>
                <h4>Request:</h4>
                <pre>Content-Type: multipart/form-data
file: [Bilddatei]</pre>
                <h4>Response:</h4>
                <pre>{
  "job_id": "uuid",
  "status": "pending"
}</pre>
            </div>
            
            <div class="endpoint">
                <h3><span class="method get">GET</span> /api/ocr/job/{job_id}</h3>
                <p>Holt den Status und die Ergebnisse eines OCR-Jobs</p>
                <h4>Response:</h4>
                <pre>{
  "job_id": "uuid",
  "filename": "image.jpg",
  "status": "completed",
  "stromzaehler": {
    "zaehlerstand": 12345.67,
    "zaehlernummer": "123456789",
    "hersteller": "EMH",
    "vertrauen": 0.95
  },
  "verarbeitungszeit": 45.2
}</pre>
            </div>
            
            <div class="endpoint">
                <h3><span class="method get">GET</span> /api/stats</h3>
                <p>Server-Statistiken für Monitoring</p>
                <h4>Response:</h4>
                <pre>{
  "total_jobs": 100,
  "pending_jobs": 2,
  "processing_jobs": 1,
  "completed_jobs": 95,
  "failed_jobs": 2,
  "average_processing_time": 42.5
}</pre>
            </div>
            
            <div class="endpoint">
                <h3><span class="method get">GET</span> /api/jobs</h3>
                <p>Liste der letzten Jobs</p>
                <h4>Parameters:</h4>
                <ul>
                    <li><code>limit</code> (optional): Anzahl Jobs (default: 20)</li>
                </ul>
            </div>
            
            <div class="endpoint">
                <h3><span class="method get">GET</span> /health</h3>
                <p>Kubernetes Health Check</p>
                <h4>Response:</h4>
                <pre>{
  "status": "healthy",
  "timestamp": "2024-01-15T10:30:00Z",
  "ocr_engine_ready": true,
  "memory_jobs": 5
}</pre>
            </div>
            
            <h2>Fehlerbehandlung</h2>
            <p>Bei Fehlern wird ein HTTP-Statuscode > 400 mit folgendem Format zurückgegeben:</p>
            <pre>{
  "error": "Fehlerbeschreibung",
  "detail": "Detaillierte Fehlermeldung",
  "timestamp": "2024-01-15T10:30:00Z"
}</pre>
            
            <h2>Unterstützte Dateiformate</h2>
            <ul>
                <li>JPEG (.jpg, .jpeg)</li>
                <li>PNG (.png)</li>
                <li>BMP (.bmp)</li>
                <li>TIFF (.tiff)</li>
            </ul>
            <p>Maximale Dateigröße: 10MB</p>
        </body>
        </html>
        """
        return HTMLResponse(content=html_content)

# Singleton-Instanz
web_interface = WebInterface()