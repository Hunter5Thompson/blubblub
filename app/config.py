"""
Zentrale Konfiguration für Stromzähler OCR Server
Kubernetes ConfigMap & Environment Variables ready
"""

import os
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field
from pydantic import BaseModel, Field, validator
import json

# =============================================================================
# LOGGING SETUP
# =============================================================================

def setup_logging(log_level: str = "INFO", log_format: str = None):
    """Konfiguriert Logging für den Server"""
    if log_format is None:
        log_format = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    
    logging.basicConfig(
        level=getattr(logging, log_level.upper()),
        format=log_format,
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    
    # Externe Libraries leiser machen
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("requests").setLevel(logging.WARNING)
    logging.getLogger("PIL").setLevel(logging.WARNING)

# =============================================================================
# ENVIRONMENT VARIABLE HELPERS
# =============================================================================

def get_env_bool(key: str, default: bool = False) -> bool:
    """Holt Boolean aus Environment Variable"""
    value = os.getenv(key, str(default)).lower()
    return value in ('true', '1', 'yes', 'on')

def get_env_int(key: str, default: int = 0) -> int:
    """Holt Integer aus Environment Variable"""
    try:
        return int(os.getenv(key, str(default)))
    except ValueError:
        return default

def get_env_float(key: str, default: float = 0.0) -> float:
    """Holt Float aus Environment Variable"""
    try:
        return float(os.getenv(key, str(default)))
    except ValueError:
        return default

def get_env_list(key: str, default: List[str] = None, separator: str = ",") -> List[str]:
    """Holt Liste aus Environment Variable"""
    if default is None:
        default = []
    
    value = os.getenv(key, "")
    if not value:
        return default
    
    return [item.strip() for item in value.split(separator) if item.strip()]

def get_env_json(key: str, default: Dict[str, Any] = None) -> Dict[str, Any]:
    """Holt JSON aus Environment Variable"""
    if default is None:
        default = {}
    
    value = os.getenv(key, "")
    if not value:
        return default
    
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default

# =============================================================================
# HAUPTKONFIGURATION
# =============================================================================

@dataclass
class ServerConfig:
    """Hauptkonfiguration für den OCR Server"""
    
    # === SERVER BASICS ===
    host: str = field(default_factory=lambda: os.getenv("HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: get_env_int("PORT", 8009))
    debug: bool = field(default_factory=lambda: get_env_bool("DEBUG", False))
    reload: bool = field(default_factory=lambda: get_env_bool("RELOAD", False))
    workers: int = field(default_factory=lambda: get_env_int("WORKERS", 1))
    
    # === DATEI-HANDLING ===
    max_file_size: int = field(default_factory=lambda: get_env_int("MAX_FILE_SIZE", 10 * 1024 * 1024))
    allowed_extensions: List[str] = field(default_factory=lambda: get_env_list("ALLOWED_EXTENSIONS", ['.jpg', '.jpeg', '.png', '.bmp', '.tiff']))
    upload_timeout: int = field(default_factory=lambda: get_env_int("UPLOAD_TIMEOUT", 60))
    
    # === OCR ENGINE ===
    ollama_base_url: str = field(default_factory=lambda: os.getenv("OLLAMA_BASE_URL", "http://test.ollama.apps.gisamgmt.global"))
    ollama_timeout: int = field(default_factory=lambda: get_env_int("OLLAMA_TIMEOUT", 600))
    ollama_model: str = field(default_factory=lambda: os.getenv("OLLAMA_MODEL", "gemma3:27b-it-q8_0"))
    
    # === PERFORMANCE ===
    max_concurrent_jobs: int = field(default_factory=lambda: get_env_int("MAX_CONCURRENT_JOBS", 5))
    job_timeout_minutes: int = field(default_factory=lambda: get_env_int("JOB_TIMEOUT_MINUTES", 10))
    max_jobs_in_memory: int = field(default_factory=lambda: get_env_int("MAX_JOBS_IN_MEMORY", 1000))
    
    # === MEMORY MANAGEMENT ===
    job_history_ttl_hours: int = field(default_factory=lambda: get_env_int("JOB_HISTORY_TTL_HOURS", 2))
    cleanup_interval_minutes: int = field(default_factory=lambda: get_env_int("CLEANUP_INTERVAL_MINUTES", 30))
    enable_job_history: bool = field(default_factory=lambda: get_env_bool("ENABLE_JOB_HISTORY", True))
    
    # === SECURITY ===
    secret_key: str = field(default_factory=lambda: os.getenv("SECRET_KEY", "change-in-production"))
    require_auth: bool = field(default_factory=lambda: get_env_bool("REQUIRE_AUTH", False))
    cors_origins: List[str] = field(default_factory=lambda: get_env_list("CORS_ORIGINS", ["*"]))
    
    # === LOGGING ===
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    log_format: str = field(default_factory=lambda: os.getenv("LOG_FORMAT", "%(asctime)s - %(name)s - %(levelname)s - %(message)s"))
    access_log: bool = field(default_factory=lambda: get_env_bool("ACCESS_LOG", True))
    
    # === KUBERNETES ===
    health_check_timeout: int = field(default_factory=lambda: get_env_int("HEALTH_CHECK_TIMEOUT", 5))
    readiness_probe_delay: int = field(default_factory=lambda: get_env_int("READINESS_PROBE_DELAY", 30))
    liveness_probe_delay: int = field(default_factory=lambda: get_env_int("LIVENESS_PROBE_DELAY", 30))
    
    # === FEATURES ===
    enable_admin_interface: bool = field(default_factory=lambda: get_env_bool("ENABLE_ADMIN_INTERFACE", True))
    enable_api_docs: bool = field(default_factory=lambda: get_env_bool("ENABLE_API_DOCS", True))
    enable_metrics: bool = field(default_factory=lambda: get_env_bool("ENABLE_METRICS", True))
    enable_webhooks: bool = field(default_factory=lambda: get_env_bool("ENABLE_WEBHOOKS", False))
    
    # === MONITORING ===
    prometheus_enabled: bool = field(default_factory=lambda: get_env_bool("PROMETHEUS_ENABLED", False))
    prometheus_port: int = field(default_factory=lambda: get_env_int("PROMETHEUS_PORT", 9090))
    sentry_dsn: str = field(default_factory=lambda: os.getenv("SENTRY_DSN", ""))
    
    # === PATHS ===
    base_dir: Path = field(default_factory=lambda: Path(__file__).parent.parent)
    static_dir: Path = field(default_factory=lambda: Path(__file__).parent.parent / "static")
    templates_dir: Path = field(default_factory=lambda: Path(__file__).parent.parent / "templates")
    
    def __post_init__(self):
        """Post-Initialisierung für Validierung"""
        # Verzeichnisse erstellen
        self.static_dir.mkdir(exist_ok=True)
        self.templates_dir.mkdir(exist_ok=True)
        
        # Logging konfigurieren
        setup_logging(self.log_level, self.log_format)
        
        # Validierungen
        if self.max_concurrent_jobs < 1:
            raise ValueError("max_concurrent_jobs muss mindestens 1 sein")
        
        if self.job_timeout_minutes < 1:
            raise ValueError("job_timeout_minutes muss mindestens 1 sein")
        
        if not self.secret_key or self.secret_key == "change-in-production":
            if not self.debug:
                logging.warning("⚠️ SECRET_KEY sollte in Produktion geändert werden!")
    
    @property
    def file_size_mb(self) -> float:
        """Dateigröße in MB"""
        return self.max_file_size / (1024 * 1024)
    
    @property
    def is_production(self) -> bool:
        """Ist Produktionsumgebung"""
        return not self.debug and self.secret_key != "change-in-production"
    
    def get_uvicorn_config(self) -> Dict[str, Any]:
        """Uvicorn-Konfiguration (ohne deprecated debug parameter)"""
        return {
            "host": self.host,
            "port": self.port,
            "reload": self.reload,
            "workers": self.workers,
            "access_log": self.access_log,
            "log_level": self.log_level.lower()
        }

@dataclass
class OCREngineConfig:
    """OCR Engine spezifische Konfiguration"""
    
    # === BILDVERARBEITUNG ===
    max_image_size: tuple = field(default_factory=lambda: (
        get_env_int("MAX_IMAGE_WIDTH", 1920),
        get_env_int("MAX_IMAGE_HEIGHT", 1080)
    ))
    contrast_factor: float = field(default_factory=lambda: get_env_float("CONTRAST_FACTOR", 1.3))
    brightness_factor: float = field(default_factory=lambda: get_env_float("BRIGHTNESS_FACTOR", 1.1))
    sharpen_factor: float = field(default_factory=lambda: get_env_float("SHARPEN_FACTOR", 1.2))
    
    # === VLM KONFIGURATION ===
    vlm_timeout: int = field(default_factory=lambda: get_env_int("VLM_TIMEOUT", 600))
    vlm_max_tokens: int = field(default_factory=lambda: get_env_int("VLM_MAX_TOKENS", 1500))
    vlm_temperature: float = field(default_factory=lambda: get_env_float("VLM_TEMPERATURE", 0.05))
    
    # === EASYOCR ===
    easyocr_languages: List[str] = field(default_factory=lambda: get_env_list("EASYOCR_LANGUAGES", ["de", "en"]))
    easyocr_confidence_threshold: float = field(default_factory=lambda: get_env_float("EASYOCR_CONFIDENCE_THRESHOLD", 0.3))
    easyocr_gpu: bool = field(default_factory=lambda: get_env_bool("EASYOCR_GPU", False))
    
    # === BARCODE ===
    barcode_timeout: float = field(default_factory=lambda: get_env_float("BARCODE_TIMEOUT", 5.0))
    barcode_preprocessing_steps: int = field(default_factory=lambda: get_env_int("BARCODE_PREPROCESSING_STEPS", 3))
    
    # === OPTIMIERUNGEN ===
    enable_display_detection: bool = field(default_factory=lambda: get_env_bool("ENABLE_DISPLAY_DETECTION", True))
    enable_barcode_parallel: bool = field(default_factory=lambda: get_env_bool("ENABLE_BARCODE_PARALLEL", True))
    enable_image_variants: bool = field(default_factory=lambda: get_env_bool("ENABLE_IMAGE_VARIANTS", True))

# =============================================================================
# KONFIGURATION FACTORY
# =============================================================================

class ConfigFactory:
    """Factory für Konfigurationen"""
    
    @staticmethod
    def create_server_config() -> ServerConfig:
        """Erstellt Server-Konfiguration"""
        return ServerConfig()
    
    @staticmethod
    def create_ocr_config() -> OCREngineConfig:
        """Erstellt OCR Engine-Konfiguration"""
        return OCREngineConfig()
    
    @staticmethod
    def create_job_manager_config() -> Dict[str, Any]:
        """Erstellt Job Manager-Konfiguration"""
        return {
            'max_jobs': get_env_int("MAX_JOBS_IN_MEMORY", 1000),
            'ttl_hours': get_env_int("JOB_HISTORY_TTL_HOURS", 2),
            'cleanup_interval_minutes': get_env_int("CLEANUP_INTERVAL_MINUTES", 30),
            'enable_metrics': get_env_bool("ENABLE_METRICS", True)
        }
    
    @staticmethod
    def validate_environment() -> Dict[str, Any]:
        """Validiert Environment Variables"""
        issues = []
        warnings = []
        
        # Kritische Validierungen
        if get_env_int("MAX_CONCURRENT_JOBS", 5) < 1:
            issues.append("MAX_CONCURRENT_JOBS muss mindestens 1 sein")
        
        if get_env_int("JOB_TIMEOUT_MINUTES", 10) < 1:
            issues.append("JOB_TIMEOUT_MINUTES muss mindestens 1 sein")
        
        if get_env_int("MAX_FILE_SIZE", 10 * 1024 * 1024) < 1024:
            issues.append("MAX_FILE_SIZE zu klein (min. 1024 Bytes)")
        
        # Warnungen
        if os.getenv("SECRET_KEY", "change-in-production") == "change-in-production":
            warnings.append("SECRET_KEY sollte in Produktion geändert werden")
        
        if not os.getenv("OLLAMA_BASE_URL"):
            warnings.append("OLLAMA_BASE_URL nicht gesetzt, nutze Default")
        
        return {
            'valid': len(issues) == 0,
            'issues': issues,
            'warnings': warnings
        }

# =============================================================================
# SINGLETON PATTERN
# =============================================================================

_server_config = None
_ocr_config = None

def get_server_config() -> ServerConfig:
    """Singleton Server Config"""
    global _server_config
    if _server_config is None:
        _server_config = ConfigFactory.create_server_config()
    return _server_config

def get_ocr_config() -> OCREngineConfig:
    """Singleton OCR Config"""
    global _ocr_config
    if _ocr_config is None:
        _ocr_config = ConfigFactory.create_ocr_config()
    return _ocr_config

def reload_config():
    """Lädt Konfiguration neu"""
    global _server_config, _ocr_config
    _server_config = None
    _ocr_config = None

# =============================================================================
# ENVIRONMENT VALIDATION
# =============================================================================

def validate_environment_on_startup():
    """Validiert Environment beim Startup"""
    validation = ConfigFactory.validate_environment()
    
    if not validation['valid']:
        for issue in validation['issues']:
            logging.error(f"❌ {issue}")
        raise ValueError("Environment-Validierung fehlgeschlagen")
    
    for warning in validation['warnings']:
        logging.warning(f"⚠️ {warning}")
    
    logging.info("✅ Environment-Validierung erfolgreich")

# =============================================================================
# KUBERNETES HEALTH CHECK CONFIG
# =============================================================================

@dataclass
class HealthCheckConfig:
    """Kubernetes Health Check Konfiguration"""
    
    # Liveness Probe
    liveness_endpoint: str = "/health"
    liveness_timeout: int = field(default_factory=lambda: get_env_int("LIVENESS_TIMEOUT", 5))
    liveness_period: int = field(default_factory=lambda: get_env_int("LIVENESS_PERIOD", 30))
    liveness_failure_threshold: int = field(default_factory=lambda: get_env_int("LIVENESS_FAILURE_THRESHOLD", 3))
    
    # Readiness Probe
    readiness_endpoint: str = "/health/ready"
    readiness_timeout: int = field(default_factory=lambda: get_env_int("READINESS_TIMEOUT", 5))
    readiness_period: int = field(default_factory=lambda: get_env_int("READINESS_PERIOD", 10))
    readiness_failure_threshold: int = field(default_factory=lambda: get_env_int("READINESS_FAILURE_THRESHOLD", 3))
    
    # Startup Probe
    startup_endpoint: str = "/health/startup"
    startup_timeout: int = field(default_factory=lambda: get_env_int("STARTUP_TIMEOUT", 10))
    startup_period: int = field(default_factory=lambda: get_env_int("STARTUP_PERIOD", 10))
    startup_failure_threshold: int = field(default_factory=lambda: get_env_int("STARTUP_FAILURE_THRESHOLD", 30))

def get_health_config() -> HealthCheckConfig:
    """Holt Health Check Konfiguration"""
    return HealthCheckConfig()

# =============================================================================
# DEVELOPMENT HELPERS
# =============================================================================

def print_config_summary():
    """Druckt Konfigurationszusammenfassung"""
    server_config = get_server_config()
    ocr_config = get_ocr_config()
    
    print("\n" + "="*50)
    print("🔋 STROMZÄHLER OCR SERVER KONFIGURATION")
    print("="*50)
    print(f"Server: {server_config.host}:{server_config.port}")
    print(f"Debug: {server_config.debug}")
    print(f"Workers: {server_config.workers}")
    print(f"Max Concurrent Jobs: {server_config.max_concurrent_jobs}")
    print(f"Max File Size: {server_config.file_size_mb:.1f}MB")
    print(f"Job Timeout: {server_config.job_timeout_minutes} min")
    print(f"Ollama URL: {server_config.ollama_base_url}")
    print(f"Log Level: {server_config.log_level}")
    print(f"Features: Admin={server_config.enable_admin_interface}, Metrics={server_config.enable_metrics}")
    print("="*50 + "\n")

def create_env_template():
    """Erstellt .env Template"""
    template = """# Stromzähler OCR Server Environment Configuration

# === SERVER ===
HOST=0.0.0.0
PORT=8009
DEBUG=false
WORKERS=1

# === DATEI-HANDLING ===
MAX_FILE_SIZE=10485760
ALLOWED_EXTENSIONS=.jpg,.jpeg,.png,.bmp,.tiff

# === OCR ENGINE ===
OLLAMA_BASE_URL=http://test.ollama.apps.gisamgmt.global
OLLAMA_MODEL=gemma3:27b-it-q8_0
OLLAMA_TIMEOUT=600

# === PERFORMANCE ===
MAX_CONCURRENT_JOBS=5
JOB_TIMEOUT_MINUTES=10
MAX_JOBS_IN_MEMORY=1000

# === MEMORY MANAGEMENT ===
JOB_HISTORY_TTL_HOURS=2
CLEANUP_INTERVAL_MINUTES=30

# === SECURITY ===
SECRET_KEY=change-in-production
REQUIRE_AUTH=false
CORS_ORIGINS=*

# === LOGGING ===
LOG_LEVEL=INFO
ACCESS_LOG=true

# === FEATURES ===
ENABLE_ADMIN_INTERFACE=true
ENABLE_API_DOCS=true
ENABLE_METRICS=true

# === OCR OPTIMIERUNGEN ===
MAX_IMAGE_WIDTH=1920
MAX_IMAGE_HEIGHT=1080
CONTRAST_FACTOR=1.3
BRIGHTNESS_FACTOR=1.1
EASYOCR_LANGUAGES=de,en
EASYOCR_CONFIDENCE_THRESHOLD=0.3
BARCODE_TIMEOUT=5.0

# === KUBERNETES ===
HEALTH_CHECK_TIMEOUT=5
READINESS_PROBE_DELAY=30
LIVENESS_PROBE_DELAY=30
"""
    
    with open('.env.template', 'w') as f:
        f.write(template)
    
    print("✅ .env.template erstellt")

# =============================================================================
# MAIN EXECUTION
# =============================================================================

if __name__ == "__main__":
    # Entwicklungs-Utilities
    import sys
    
    if len(sys.argv) > 1:
        if sys.argv[1] == "validate":
            validate_environment_on_startup()
        elif sys.argv[1] == "summary":
            print_config_summary()
        elif sys.argv[1] == "template":
            create_env_template()
        else:
            print("Verfügbare Kommandos: validate, summary, template")
    else:
        print_config_summary()