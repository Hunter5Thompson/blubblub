#schemas.py

"""
Pydantic Models für Stromzähler OCR Server
Definiert alle Request/Response Schemas
"""

from pydantic import BaseModel, Field, ConfigDict
from typing import Optional, List, Dict, Any
from datetime import datetime
from dataclasses import dataclass, asdict
import threading
from collections import defaultdict

# =============================================================================
# API REQUEST/RESPONSE MODELS
# =============================================================================

class OCRJobResponse(BaseModel):
    """Response für OCR-Jobs"""
    job_id: str
    filename: str
    status: str  # pending, processing, completed, failed
    created_at: str
    completed_at: Optional[str] = None
    
    # Ergebnisse (nur bei completed)
    stromzaehler: Optional[Dict[str, Any]] = None  # Stromzaehler als Dict
    verarbeitungszeit: Optional[float] = None
    error_message: Optional[str] = None
    
    # Metadaten
    file_size_mb: Optional[float] = None

class OCRUploadRequest(BaseModel):
    """Request für OCR-Upload (falls erweitert)"""
    priority: Optional[str] = Field("normal", description="Job-Priorität: low, normal, high")
    webhook_url: Optional[str] = Field(None, description="Webhook für Benachrichtigungen")
    options: Optional[Dict[str, Any]] = Field(default_factory=dict, description="Zusätzliche OCR-Optionen")

class OCRUploadResponse(BaseModel):
    """Response für OCR-Upload"""
    job_id: str
    status: str
    message: str
    estimated_time: Optional[str] = None

class ServerStats(BaseModel):
    """Server-Statistiken für Monitoring"""
    total_jobs: int
    pending_jobs: int
    processing_jobs: int
    completed_jobs: int
    failed_jobs: int
    average_processing_time: float
    active_jobs_count: int
    memory_usage: int
    server_version: str = "2.0.0"

class HealthStatus(BaseModel):
    """Health Check Response für Kubernetes"""
    status: str  # healthy, unhealthy, degraded
    timestamp: str
    version: str = "2.0.0"
    
    # Service-Status
    ocr_engine_ready: bool
    memory_jobs: int
    
    # Optionale Details
    uptime_seconds: Optional[int] = None
    last_job_processed: Optional[str] = None
    
    # Kubernetes-spezifisch
    ready: bool = True
    live: bool = True

class JobListResponse(BaseModel):
    """Response für Job-Listen"""
    jobs: List[OCRJobResponse]
    total_count: int
    page: int
    page_size: int
    has_next: bool

class ErrorResponse(BaseModel):
    """Standard Error Response"""
    error: str
    detail: Optional[str] = None
    error_code: Optional[str] = None
    timestamp: str = Field(default_factory=lambda: datetime.utcnow().isoformat())

# =============================================================================
# INTERNAL DATA MODELS
# =============================================================================

@dataclass
class JobStatus:
    """Lightweight Job Status für In-Memory Storage"""
    id: str
    filename: str
    status: str  # pending, processing, completed, failed
    created_at: datetime
    completed_at: Optional[datetime] = None
    
    # Ergebnisse
    result: Optional[Any] = None  # Stromzaehler Objekt
    verarbeitungszeit: Optional[float] = None
    error_message: Optional[str] = None
    
    # Metadaten
    file_size_mb: Optional[float] = None
    priority: str = "normal"
    
    # Erweiterte Metadaten
    client_info: Optional[Dict[str, str]] = None
    retry_count: int = 0
    
    def to_dict(self) -> Dict[str, Any]:
        """Konvertiert zu Dictionary für JSON Response"""
        data = asdict(self)
        
        # Datetime zu ISO String
        data['created_at'] = self.created_at.isoformat()
        if self.completed_at:
            data['completed_at'] = self.completed_at.isoformat()
        
        # Stromzähler-Result zu Dict
        if self.result and hasattr(self.result, 'model_dump'):
            data['stromzaehler'] = self.result.model_dump()
        elif self.result:
            data['stromzaehler'] = self.result
        
        return data
    
    def to_response(self) -> OCRJobResponse:
        """Konvertiert zu Pydantic Response Model"""
        return OCRJobResponse(
            job_id=self.id,
            filename=self.filename,
            status=self.status,
            created_at=self.created_at.isoformat(),
            completed_at=self.completed_at.isoformat() if self.completed_at else None,
            stromzaehler=self.result.model_dump() if self.result and hasattr(self.result, 'model_dump') else None,
            verarbeitungszeit=self.verarbeitungszeit,
            error_message=self.error_message,
            file_size_mb=self.file_size_mb
        )

# =============================================================================
# CONFIGURATION MODELS
# =============================================================================

class ServerConfig(BaseModel):
    """Server-Konfiguration als Pydantic Model"""
    model_config = ConfigDict(extra='ignore')
    
    # Datei-Handling
    max_file_size: int = Field(10 * 1024 * 1024, description="Maximale Dateigröße in Bytes")
    allowed_extensions: List[str] = Field(
        ['.jpg', '.jpeg', '.png', '.bmp', '.tiff'], 
        description="Erlaubte Dateierweiterungen"
    )
    
    # OCR Engine
    ollama_base_url: str = Field("http://test.ollama.apps.gisamgmt.global", description="Ollama Server URL")
    
    # Performance
    max_concurrent_jobs: int = Field(5, description="Maximale parallele Jobs")
    job_timeout_minutes: int = Field(10, description="Job-Timeout in Minuten")
    
    # Memory Management
    job_history_ttl_hours: int = Field(2, description="Job-History TTL in Stunden")
    cleanup_interval_minutes: int = Field(30, description="Cleanup-Intervall in Minuten")
    
    # Kubernetes
    health_check_timeout: int = Field(5, description="Health Check Timeout")
    
    # Features
    enable_job_history: bool = Field(True, description="Job-History aktivieren")
    enable_batch_processing: bool = Field(False, description="Batch-Processing aktivieren")
    enable_webhooks: bool = Field(False, description="Webhook-Benachrichtigungen aktivieren")
    
    # Logging
    log_level: str = Field("INFO", description="Log-Level")
    log_format: str = Field("%(asctime)s - %(name)s - %(levelname)s - %(message)s", description="Log-Format")

class OCREngineConfig(BaseModel):
    """OCR Engine spezifische Konfiguration"""
    model_config = ConfigDict(extra='ignore')
    
    # Bildverarbeitung
    max_image_size: tuple = Field((1920, 1080), description="Maximale Bildgröße")
    contrast_factor: float = Field(1.3, description="Kontrast-Faktor")
    brightness_factor: float = Field(1.1, description="Helligkeit-Faktor")
    
    # VLM Konfiguration
    vlm_timeout: int = Field(600, description="VLM Timeout in Sekunden")
    vlm_max_tokens: int = Field(1500, description="VLM Max Tokens")
    vlm_temperature: float = Field(0.05, description="VLM Temperature")
    
    # EasyOCR
    easyocr_languages: List[str] = Field(['de', 'en'], description="EasyOCR Sprachen")
    easyocr_confidence_threshold: float = Field(0.3, description="EasyOCR Konfidenz-Schwellwert")
    
    # Barcode
    barcode_timeout: float = Field(5.0, description="Barcode Timeout")

# =============================================================================
# VALIDATION MODELS
# =============================================================================

class FileValidationResult(BaseModel):
    """Ergebnis der Datei-Validierung"""
    valid: bool
    filename: str
    file_size: int
    file_size_mb: float
    file_extension: str
    mime_type: Optional[str] = None
    error_message: Optional[str] = None
    
    @classmethod
    def create_valid(cls, filename: str, file_size: int, mime_type: str = None) -> 'FileValidationResult':
        """Erstellt valides Validierungsergebnis"""
        from pathlib import Path
        return cls(
            valid=True,
            filename=filename,
            file_size=file_size,
            file_size_mb=file_size / (1024 * 1024),
            file_extension=Path(filename).suffix.lower(),
            mime_type=mime_type
        )
    
    @classmethod
    def create_invalid(cls, filename: str, error_message: str) -> 'FileValidationResult':
        """Erstellt invalides Validierungsergebnis"""
        from pathlib import Path
        return cls(
            valid=False,
            filename=filename,
            file_size=0,
            file_size_mb=0.0,
            file_extension=Path(filename).suffix.lower(),
            error_message=error_message
        )

# =============================================================================
# BATCH PROCESSING MODELS (Future Extension)
# =============================================================================

class BatchJobRequest(BaseModel):
    """Request für Batch-Processing"""
    job_name: str
    file_count: int
    priority: str = "normal"
    webhook_url: Optional[str] = None
    options: Optional[Dict[str, Any]] = None

class BatchJobResponse(BaseModel):
    """Response für Batch-Processing"""
    batch_id: str
    job_name: str
    status: str
    created_at: str
    
    # Progress
    total_files: int
    processed_files: int
    failed_files: int
    
    # Results
    results: List[OCRJobResponse] = Field(default_factory=list)

# =============================================================================
# WEBHOOK MODELS (Future Extension)
# =============================================================================

class WebhookPayload(BaseModel):
    """Webhook-Payload für Benachrichtigungen"""
    event_type: str  # job_completed, job_failed, batch_completed
    job_id: str
    timestamp: str
    
    # Job-Daten
    job_status: str
    filename: str
    
    # Ergebnisse (falls vorhanden)
    result: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None

# =============================================================================
# UTILITY FUNCTIONS
# =============================================================================

def create_error_response(error: str, detail: str = None, error_code: str = None) -> ErrorResponse:
    """Hilfsfunktion für Error-Responses"""
    return ErrorResponse(
        error=error,
        detail=detail,
        error_code=error_code
    )

def validate_job_status(status: str) -> bool:
    """Validiert Job-Status"""
    valid_statuses = {'pending', 'processing', 'completed', 'failed'}
    return status in valid_statuses

def validate_priority(priority: str) -> bool:
    """Validiert Job-Priorität"""
    valid_priorities = {'low', 'normal', 'high'}
    return priority in valid_priorities