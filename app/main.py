"""
Haupt-FastAPI Anwendung für Stromzähler OCR Server
Kubernetes-ready, modularer Aufbau, Service-Mitarbeiter optimiert
"""

import asyncio
import tempfile
import time
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict, Any

import uvicorn
from fastapi import FastAPI, UploadFile, File, HTTPException, BackgroundTasks, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

import sys
import os

# Füge Parent-Verzeichnis zu Python Path hinzu
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Lokale Imports (ohne 'app.' Präfix)
from config import (
    get_server_config, get_ocr_config, validate_environment_on_startup,
    print_config_summary, ConfigFactory
)
from models.schemas import (
    OCRJobResponse, OCRUploadResponse, ServerStats, HealthStatus,
    ErrorResponse, create_error_response, FileValidationResult
)
from services.job_manager import get_job_manager, shutdown_job_manager
from web.interface import web_interface
from stromzaehler_logik import RobusterStromzaehlerOCR, OCRConfig

# =============================================================================
# LOGGING SETUP
# =============================================================================

logger = logging.getLogger(__name__)

# =============================================================================
# GLOBAL VARIABLES
# =============================================================================

# Globale Instanzen
ocr_engine: Optional[RobusterStromzaehlerOCR] = None
job_manager = None
job_semaphore: Optional[asyncio.Semaphore] = None
server_start_time: Optional[datetime] = None

# =============================================================================
# STARTUP & SHUTDOWN LOGIC
# =============================================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application Lifespan Management für Kubernetes"""
    global ocr_engine, job_manager, job_semaphore, server_start_time
    
    # === STARTUP ===
    logger.info("🚀 Starte Stromzähler OCR Server...")
    server_start_time = datetime.utcnow()
    
    try:
        # Environment validieren
        validate_environment_on_startup()
        
        # Konfigurationen laden
        server_config = get_server_config()
        ocr_config_data = get_ocr_config()
        
        # Job Manager initialisieren
        job_manager_config = ConfigFactory.create_job_manager_config()
        job_manager = get_job_manager(job_manager_config)
        
        # OCR Engine initialisieren
        ocr_config = OCRConfig(
            max_image_size=ocr_config_data.max_image_size,
            contrast_factor=ocr_config_data.contrast_factor,
            brightness_factor=ocr_config_data.brightness_factor,
            sharpen_factor=ocr_config_data.sharpen_factor,
            vlm_timeout=ocr_config_data.vlm_timeout,
            vlm_max_tokens=ocr_config_data.vlm_max_tokens,
            vlm_temperature=ocr_config_data.vlm_temperature,
            easyocr_languages=ocr_config_data.easyocr_languages,
            easyocr_confidence_threshold=ocr_config_data.easyocr_confidence_threshold,
            barcode_timeout=ocr_config_data.barcode_timeout,
            barcode_preprocessing_steps=ocr_config_data.barcode_preprocessing_steps,
            easyocr_gpu=ocr_config_data.easyocr_gpu
        )
        
        ocr_engine = RobusterStromzaehlerOCR(
            base_url=server_config.ollama_base_url,
            config=ocr_config
        )
        
        # Semaphore für parallele Jobs
        job_semaphore = asyncio.Semaphore(server_config.max_concurrent_jobs)
        
        # Cleanup Task starten
        cleanup_task = asyncio.create_task(periodic_cleanup())
        
        logger.info("✅ Server erfolgreich gestartet")
        logger.info(f"📊 Max parallele Jobs: {server_config.max_concurrent_jobs}")
        logger.info(f"🔗 Ollama URL: {server_config.ollama_base_url}")
        
        yield
        
    except Exception as e:
        logger.error(f"❌ Startup-Fehler: {e}")
        raise
    
    # === SHUTDOWN ===
    logger.info("🛑 Starte Graceful Shutdown...")
    
    try:
        # Cleanup Task stoppen
        if 'cleanup_task' in locals():
            cleanup_task.cancel()
            try:
                await cleanup_task
            except asyncio.CancelledError:
                pass
        
        # Job Manager herunterfahren
        if job_manager:
            shutdown_job_manager()
        
        logger.info("✅ Server sauber beendet")
        
    except Exception as e:
        logger.error(f"❌ Shutdown-Fehler: {e}")

async def periodic_cleanup():
    """Periodische Aufräumarbeiten"""
    server_config = get_server_config()
    
    while True:
        try:
            await asyncio.sleep(server_config.cleanup_interval_minutes * 60)
            
            # Job Manager Cleanup wird automatisch ausgeführt
            # Zusätzliche Cleanup-Aufgaben hier
            
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.error(f"Cleanup-Fehler: {e}")

# =============================================================================
# FASTAPI APP SETUP
# =============================================================================

# Konfiguration laden
server_config = get_server_config()

# FastAPI App erstellen
app = FastAPI(
    title="Stromzähler OCR Server",
    description="Kubernetes-ready OCR Service für Service-Mitarbeiter",
    version="2.0.0",
    lifespan=lifespan,
    docs_url="/docs" if server_config.enable_api_docs else None,
    redoc_url="/redoc" if server_config.enable_api_docs else None
)

# CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=server_config.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static Files (falls vorhanden)
if server_config.static_dir.exists():
    app.mount("/static", StaticFiles(directory=server_config.static_dir), name="static")

# =============================================================================
# AUTHENTICATION (Optional)
# =============================================================================

security = HTTPBearer(auto_error=False)

async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    """Einfache Bearer Token Authentication"""
    if not server_config.require_auth:
        return {"authenticated": True}
    
    if not credentials or credentials.credentials != server_config.secret_key:
        raise HTTPException(
            status_code=401,
            detail="Ungültige Authentifizierung",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    return {"authenticated": True}

# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def validate_uploaded_file(file: UploadFile) -> FileValidationResult:
    """Validiert hochgeladene Datei"""
    if not file.filename:
        return FileValidationResult.create_invalid("", "Keine Datei ausgewählt")
    
    # Dateierweiterung prüfen
    file_extension = Path(file.filename).suffix.lower()
    if file_extension not in server_config.allowed_extensions:
        return FileValidationResult.create_invalid(
            file.filename,
            f"Nicht unterstütztes Format. Erlaubt: {', '.join(server_config.allowed_extensions)}"
        )
    
    # Dateigröße wird später geprüft nach dem Lesen
    return FileValidationResult.create_valid(file.filename, 0, file.content_type)

async def process_ocr_job(job_id: str, file_content: bytes, filename: str, debug: bool = False):
    """Verarbeitet OCR-Job im Hintergrund"""
    async with job_semaphore:
        start_time = time.time()
        
        try:
            # Job-Status auf processing setzen
            job_manager.update_job_status(job_id, "processing")
            logger.info(f"🔍 Starte OCR für Job {job_id} ({filename})")
            
            # Temporäre Datei erstellen
            with tempfile.NamedTemporaryFile(
                suffix=Path(filename).suffix,
                delete=False
            ) as tmp_file:
                tmp_file.write(file_content)
                tmp_path = Path(tmp_file.name)
            
            try:
                # OCR-Analyse ausführen
                ergebnis = await asyncio.to_thread(
                    ocr_engine.analysiere_stromzaehler,
                    tmp_path,
                    debug=debug
                )
                
                verarbeitungszeit = time.time() - start_time
                
                # Erfolgreiche Verarbeitung
                job_manager.update_job_status(
                    job_id,
                    "completed",
                    result=ergebnis.stromzaehler,
                    verarbeitungszeit=verarbeitungszeit
                )
                
                logger.info(f"✅ OCR-Job {job_id} abgeschlossen in {verarbeitungszeit:.2f}s")
                
            finally:
                # Temporäre Datei löschen
                tmp_path.unlink(missing_ok=True)
                
        except asyncio.TimeoutError:
            job_manager.update_job_status(
                job_id,
                "timeout",
                error_message="Job-Timeout erreicht"
            )
            logger.warning(f"⏰ OCR-Job {job_id} Timeout")
            
        except Exception as e:
            job_manager.update_job_status(
                job_id,
                "failed",
                error_message=str(e)
            )
            logger.error(f"❌ OCR-Job {job_id} fehlgeschlagen: {e}")

# =============================================================================
# WEB INTERFACE ROUTES
# =============================================================================

@app.get("/", response_class=web_interface.get_main_interface().__class__)
async def main_interface(request: Request):
    """Hauptinterface für Service-Mitarbeiter"""
    return web_interface.get_main_interface(request)

@app.get("/admin", response_class=web_interface.get_admin_interface().__class__)
async def admin_interface(request: Request, user=Depends(get_current_user)):
    """Admin-Interface (falls aktiviert)"""
    if not server_config.enable_admin_interface:
        raise HTTPException(status_code=404, detail="Admin-Interface deaktiviert")
    return web_interface.get_admin_interface(request)

@app.get("/api-docs", response_class=web_interface.get_api_docs_interface().__class__)
async def api_docs():
    """API-Dokumentation"""
    if not server_config.enable_api_docs:
        raise HTTPException(status_code=404, detail="API-Docs deaktiviert")
    return web_interface.get_api_docs_interface()

# =============================================================================
# API ENDPOINTS
# =============================================================================

@app.post("/api/ocr/upload", response_model=OCRUploadResponse)
async def upload_image(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    debug: bool = False,
    user=Depends(get_current_user)
):
    """Upload eines Bildes für OCR-Analyse"""
    
    # Datei-Validierung
    validation = validate_uploaded_file(file)
    if not validation.valid:
        raise HTTPException(status_code=400, detail=validation.error_message)
    
    # Datei lesen und Größe prüfen
    file_content = await file.read()
    file_size = len(file_content)
    
    if file_size > server_config.max_file_size:
        raise HTTPException(
            status_code=400,
            detail=f"Datei zu groß. Maximum: {server_config.file_size_mb:.1f}MB"
        )
    
    # Job erstellen
    job_id = job_manager.create_job(
        filename=file.filename,
        file_size_mb=file_size / (1024 * 1024),
        priority="normal"
    )
    
    # Background-Task starten
    background_tasks.add_task(process_ocr_job, job_id, file_content, file.filename, debug)
    
    logger.info(f"📤 Neuer OCR-Job erstellt: {job_id} ({file.filename})")
    
    return OCRUploadResponse(
        job_id=job_id,
        status="pending",
        message="Bild wird verarbeitet",
        estimated_time=f"~{server_config.job_timeout_minutes} Minuten"
    )

@app.get("/api/ocr/job/{job_id}", response_model=OCRJobResponse)
async def get_job_status(job_id: str):
    """Job-Status und Ergebnisse abrufen"""
    
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job nicht gefunden")
    
    return job.to_response()

@app.delete("/api/ocr/job/{job_id}")
async def cancel_job(job_id: str, user=Depends(get_current_user)):
    """Job abbrechen"""
    
    success = job_manager.cancel_job(job_id)
    if not success:
        raise HTTPException(
            status_code=404,
            detail="Job nicht gefunden oder kann nicht abgebrochen werden"
        )
    
    return {"message": "Job erfolgreich abgebrochen"}

@app.get("/api/stats", response_model=ServerStats)
async def get_server_stats():
    """Server-Statistiken für Monitoring"""
    if not server_config.enable_metrics:
        raise HTTPException(status_code=404, detail="Metriken deaktiviert")
    
    return job_manager.get_stats()

@app.get("/api/stats/detailed")
async def get_detailed_stats(user=Depends(get_current_user)):
    """Erweiterte Statistiken"""
    if not server_config.enable_metrics:
        raise HTTPException(status_code=404, detail="Metriken deaktiviert")
    
    return job_manager.get_detailed_stats()

@app.get("/api/jobs")
async def list_jobs(
    limit: int = 20,
    status: Optional[str] = None,
    user=Depends(get_current_user)
):
    """Liste von Jobs"""
    
    if status:
        jobs = job_manager.get_jobs_by_status(status, limit)
    else:
        jobs = job_manager.get_recent_jobs(limit)
    
    return [job.to_response() for job in jobs]

@app.get("/api/queue")
async def get_queue_info(user=Depends(get_current_user)):
    """Queue-Informationen"""
    return job_manager.get_job_queue_info()

# =============================================================================
# HEALTH CHECK ENDPOINTS
# =============================================================================

@app.get("/health", response_model=HealthStatus)
async def health_check():
    """Kubernetes Liveness Probe"""
    try:
        # Basis-Health-Check
        is_healthy = (
            ocr_engine is not None and
            job_manager is not None and
            job_semaphore is not None
        )
        
        if not is_healthy:
            raise HTTPException(status_code=503, detail="Service nicht bereit")
        
        # Detaillierte Statistiken
        stats = job_manager.get_stats()
        uptime = (datetime.utcnow() - server_start_time).total_seconds() if server_start_time else 0
        
        return HealthStatus(
            status="healthy",
            timestamp=datetime.utcnow().isoformat(),
            ocr_engine_ready=ocr_engine is not None,
            memory_jobs=stats.active_jobs_count,
            uptime_seconds=int(uptime),
            ready=True,
            live=True
        )
        
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        raise HTTPException(status_code=503, detail="Health check failed")

@app.get("/health/ready")
async def readiness_check():
    """Kubernetes Readiness Probe"""
    try:
        # Prüfe kritische Komponenten
        if not ocr_engine:
            raise HTTPException(status_code=503, detail="OCR Engine nicht bereit")
        
        if not job_manager:
            raise HTTPException(status_code=503, detail="Job Manager nicht bereit")
        
        # Prüfe Queue-Status
        queue_info = job_manager.get_job_queue_info()
        if queue_info['pending_count'] > server_config.max_concurrent_jobs * 10:
            raise HTTPException(status_code=503, detail="Queue überlastet")
        
        return {"status": "ready", "timestamp": datetime.utcnow().isoformat()}
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Readiness check failed: {e}")
        raise HTTPException(status_code=503, detail="Readiness check failed")

@app.get("/health/startup")
async def startup_check():
    """Kubernetes Startup Probe"""
    if not server_start_time:
        raise HTTPException(status_code=503, detail="Server noch nicht gestartet")
    
    # Mindest-Startzeit abwarten
    uptime = (datetime.utcnow() - server_start_time).total_seconds()
    if uptime < 5:  # 5 Sekunden Mindest-Startzeit
        raise HTTPException(status_code=503, detail="Server startet noch")
    
    # Komponenten prüfen
    if not all([ocr_engine, job_manager, job_semaphore]):
        raise HTTPException(status_code=503, detail="Komponenten nicht bereit")
    
    return {"status": "started", "uptime_seconds": int(uptime)}

# =============================================================================
# ERROR HANDLERS
# =============================================================================

@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """Handler für HTTP-Exceptions"""
    return JSONResponse(
        status_code=exc.status_code,
        content=create_error_response(
            error=exc.detail,
            error_code=f"HTTP_{exc.status_code}"
        ).model_dump()
    )

@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    """Handler für allgemeine Exceptions"""
    logger.error(f"Unbehandelte Exception: {exc}", exc_info=True)
    
    # In Produktion keine Details preisgeben
    detail = str(exc) if server_config.debug else "Interner Serverfehler"
    
    return JSONResponse(
        status_code=500,
        content=create_error_response(
            error=detail,
            error_code="INTERNAL_SERVER_ERROR"
        ).model_dump()
    )

# =============================================================================
# MIDDLEWARE
# =============================================================================

@app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    """Middleware für Performance-Tracking"""
    start_time = time.time()
    response = await call_next(request)
    process_time = time.time() - start_time
    response.headers["X-Process-Time"] = str(process_time)
    return response

@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Request-Logging Middleware"""
    start_time = time.time()
    
    # Request Info
    client_ip = request.client.host if request.client else "unknown"
    user_agent = request.headers.get("user-agent", "unknown")
    
    response = await call_next(request)
    
    # Response Info
    process_time = time.time() - start_time
    
    # Log nur bei Fehlern oder wenn Access-Log aktiviert
    if response.status_code >= 400 or server_config.access_log:
        logger.info(
            f"{client_ip} - {request.method} {request.url.path} - "
            f"Status: {response.status_code} - Time: {process_time:.3f}s - "
            f"UA: {user_agent}"
        )
    
    return response

# =============================================================================
# ADMINISTRATIVE ENDPOINTS
# =============================================================================

@app.get("/admin/config")
async def get_config(user=Depends(get_current_user)):
    """Aktuelle Konfiguration anzeigen"""
    return {
        "server_config": {
            "host": server_config.host,
            "port": server_config.port,
            "debug": server_config.debug,
            "max_concurrent_jobs": server_config.max_concurrent_jobs,
            "max_file_size_mb": server_config.file_size_mb,
            "job_timeout_minutes": server_config.job_timeout_minutes,
            "allowed_extensions": server_config.allowed_extensions,
        },
        "ocr_config": {
            "ollama_base_url": server_config.ollama_base_url,
            "max_image_size": get_ocr_config().max_image_size,
            "easyocr_languages": get_ocr_config().easyocr_languages,
        },
        "features": {
            "admin_interface": server_config.enable_admin_interface,
            "api_docs": server_config.enable_api_docs,
            "metrics": server_config.enable_metrics,
        }
    }

@app.post("/admin/cleanup")
async def manual_cleanup(user=Depends(get_current_user)):
    """Manuelle Bereinigung auslösen"""
    old_count = len(job_manager.jobs)
    job_manager.cleanup_old_jobs()
    new_count = len(job_manager.jobs)
    
    return {
        "message": "Bereinigung durchgeführt",
        "jobs_removed": old_count - new_count,
        "jobs_remaining": new_count
    }

@app.get("/admin/system")
async def system_info(user=Depends(get_current_user)):
    """System-Informationen"""
    import psutil
    import platform
    
    return {
        "system": {
            "platform": platform.platform(),
            "python_version": platform.python_version(),
            "cpu_count": psutil.cpu_count(),
            "memory_total": psutil.virtual_memory().total,
            "memory_available": psutil.virtual_memory().available,
            "memory_percent": psutil.virtual_memory().percent,
        },
        "application": {
            "uptime_seconds": int((datetime.utcnow() - server_start_time).total_seconds()) if server_start_time else 0,
            "job_manager_active": job_manager is not None,
            "ocr_engine_active": ocr_engine is not None,
            "concurrent_jobs_limit": server_config.max_concurrent_jobs,
            "current_jobs": len(job_manager.jobs) if job_manager else 0,
        }
    }

# =============================================================================
# DEVELOPMENT ENDPOINTS
# =============================================================================

if server_config.debug:
    @app.get("/debug/test-ocr")
    async def test_ocr_engine(user=Depends(get_current_user)):
        """Test OCR Engine (nur Debug-Modus)"""
        if not ocr_engine:
            raise HTTPException(status_code=503, detail="OCR Engine nicht verfügbar")
        
        return {
            "ocr_engine_ready": True,
            "base_url": server_config.ollama_base_url,
            "config": {
                "max_image_size": get_ocr_config().max_image_size,
                "vlm_timeout": get_ocr_config().vlm_timeout,
                "easyocr_languages": get_ocr_config().easyocr_languages,
            }
        }
    
    @app.get("/debug/jobs")
    async def debug_jobs(user=Depends(get_current_user)):
        """Debug Job-Status"""
        if not job_manager:
            raise HTTPException(status_code=503, detail="Job Manager nicht verfügbar")
        
        return {
            "total_jobs": len(job_manager.jobs),
            "jobs_detail": [job.to_dict() for job in job_manager.jobs.values()],
            "queue_info": job_manager.get_job_queue_info(),
            "detailed_stats": job_manager.get_detailed_stats()
        }

# =============================================================================
# MAIN EXECUTION
# =============================================================================

def main():
    """Hauptfunktion für Server-Start"""
    # Konfigurationszusammenfassung drucken
    print_config_summary()
    
    # Uvicorn-Konfiguration
    uvicorn_config = server_config.get_uvicorn_config()
    
    # Server starten
    logger.info(f"🚀 Starte Server auf {uvicorn_config['host']}:{uvicorn_config['port']}")
    
    try:
        uvicorn.run(
            "main:app",
            **uvicorn_config
        )
    except KeyboardInterrupt:
        logger.info("👋 Server durch Benutzer beendet")
    except Exception as e:
        logger.error(f"❌ Server-Fehler: {e}")
        raise

if __name__ == "__main__":
    main()