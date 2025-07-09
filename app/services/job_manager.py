"""
Job Manager Service für In-Memory Job-Verwaltung
Thread-safe, Kubernetes-optimiert, stateless
"""

import threading
import uuid
import time
import asyncio
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Callable, Any
from collections import defaultdict, deque
from dataclasses import dataclass, field
import logging
from enum import Enum

from models.schemas import JobStatus, ServerStats

logger = logging.getLogger(__name__)

# =============================================================================
# ENUMS UND KONSTANTEN
# =============================================================================

class JobPriority(Enum):
    """Job-Prioritäten"""
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"

class JobStatusEnum(Enum):
    """Job-Status Definitionen"""
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"

# =============================================================================
# PRIORITY QUEUE FÜR JOBS
# =============================================================================

@dataclass
class PriorityJob:
    """Job mit Priorität für die Queue"""
    job_id: str
    priority: JobPriority
    created_at: datetime
    
    def __lt__(self, other):
        """Sortierung: HIGH > NORMAL > LOW, dann nach Zeit"""
        priority_order = {JobPriority.HIGH: 3, JobPriority.NORMAL: 2, JobPriority.LOW: 1}
        
        if priority_order[self.priority] != priority_order[other.priority]:
            return priority_order[self.priority] > priority_order[other.priority]
        
        return self.created_at < other.created_at

class ThreadSafePriorityQueue:
    """Thread-safe Priority Queue für Jobs"""
    
    def __init__(self):
        self._queue = []
        self._lock = threading.Lock()
    
    def put(self, job: PriorityJob):
        """Fügt Job zur Queue hinzu"""
        with self._lock:
            self._queue.append(job)
            self._queue.sort()
    
    def get(self) -> Optional[PriorityJob]:
        """Holt nächsten Job aus der Queue"""
        with self._lock:
            if self._queue:
                return self._queue.pop(0)
            return None
    
    def remove(self, job_id: str) -> bool:
        """Entfernt Job aus der Queue"""
        with self._lock:
            for i, job in enumerate(self._queue):
                if job.job_id == job_id:
                    self._queue.pop(i)
                    return True
            return False
    
    def size(self) -> int:
        """Queue-Größe"""
        with self._lock:
            return len(self._queue)
    
    def peek(self) -> Optional[PriorityJob]:
        """Schaut auf nächsten Job ohne ihn zu entfernen"""
        with self._lock:
            return self._queue[0] if self._queue else None

# =============================================================================
# ERWEITERTE JOB-METRIKEN
# =============================================================================

@dataclass
class JobMetrics:
    """Erweiterte Job-Metriken"""
    total_jobs: int = 0
    pending_jobs: int = 0
    processing_jobs: int = 0
    completed_jobs: int = 0
    failed_jobs: int = 0
    timeout_jobs: int = 0
    cancelled_jobs: int = 0
    
    # Performance-Metriken
    total_processing_time: float = 0.0
    min_processing_time: float = float('inf')
    max_processing_time: float = 0.0
    
    # Durchsatz-Metriken
    jobs_per_minute: float = 0.0
    success_rate: float = 0.0
    
    # Speicher-Metriken
    active_jobs_count: int = 0
    peak_concurrent_jobs: int = 0
    
    def get_average_processing_time(self) -> float:
        """Durchschnittliche Verarbeitungszeit"""
        if self.completed_jobs > 0:
            return self.total_processing_time / self.completed_jobs
        return 0.0
    
    def get_success_rate(self) -> float:
        """Erfolgsrate in Prozent"""
        total_finished = self.completed_jobs + self.failed_jobs + self.timeout_jobs
        if total_finished > 0:
            return (self.completed_jobs / total_finished) * 100
        return 0.0

# =============================================================================
# HAUPT-JOB-MANAGER
# =============================================================================

class InMemoryJobManager:
    """
    Erweiterte Thread-safe In-Memory Job-Verwaltung
    Optimiert für Kubernetes-Umgebungen
    """
    
    def __init__(self, 
                 max_jobs: int = 1000,
                 ttl_hours: int = 2,
                 cleanup_interval_minutes: int = 30,
                 enable_metrics: bool = True):
        
        # Konfiguration
        self.max_jobs = max_jobs
        self.ttl_hours = ttl_hours
        self.cleanup_interval_minutes = cleanup_interval_minutes
        self.enable_metrics = enable_metrics
        
        # Storage
        self.jobs: Dict[str, JobStatus] = {}
        self.priority_queue = ThreadSafePriorityQueue()
        
        # Metriken
        self.metrics = JobMetrics()
        self.processing_history = deque(maxlen=100)  # Letzte 100 Jobs für Durchsatz
        
        # Thread-Safety
        self.lock = threading.RLock()
        self._stop_cleanup = threading.Event()
        
        # Callbacks
        self.job_callbacks: Dict[str, List[Callable]] = defaultdict(list)
        
        # Cleanup-Thread starten
        self._start_cleanup_thread()
        
        logger.info(f"JobManager initialisiert (max_jobs={max_jobs}, ttl={ttl_hours}h)")
    
    def _start_cleanup_thread(self):
        """Startet Cleanup-Thread"""
        def cleanup_worker():
            while not self._stop_cleanup.wait(self.cleanup_interval_minutes * 60):
                try:
                    self.cleanup_old_jobs()
                except Exception as e:
                    logger.error(f"Cleanup-Fehler: {e}")
        
        cleanup_thread = threading.Thread(target=cleanup_worker, daemon=True)
        cleanup_thread.start()
    
    def create_job(self, 
                   filename: str, 
                   file_size_mb: float,
                   priority: str = "normal",
                   client_info: Dict[str, str] = None) -> str:
        """
        Erstellt neuen Job mit Priority Queue
        """
        job_id = str(uuid.uuid4())
        
        with self.lock:
            # Prüfe Job-Limit
            if len(self.jobs) >= self.max_jobs:
                self._enforce_job_limit()
            
            # Job erstellen
            job = JobStatus(
                id=job_id,
                filename=filename,
                status=JobStatusEnum.PENDING.value,
                created_at=datetime.utcnow(),
                file_size_mb=file_size_mb,
                priority=priority,
                client_info=client_info or {}
            )
            
            self.jobs[job_id] = job
            
            # Zur Priority Queue hinzufügen
            priority_job = PriorityJob(
                job_id=job_id,
                priority=JobPriority(priority),
                created_at=job.created_at
            )
            self.priority_queue.put(priority_job)
            
            # Metriken aktualisieren
            self._update_metrics('create', job)
            
            logger.info(f"Job erstellt: {job_id} ({filename}, {priority})")
            
            return job_id
    
    def get_next_job(self) -> Optional[str]:
        """
        Holt nächsten Job aus Priority Queue
        """
        priority_job = self.priority_queue.get()
        if priority_job:
            with self.lock:
                job = self.jobs.get(priority_job.job_id)
                if job and job.status == JobStatusEnum.PENDING.value:
                    return priority_job.job_id
        return None
    
    def update_job_status(self, 
                         job_id: str, 
                         status: str, 
                         **kwargs):
        """
        Aktualisiert Job-Status mit erweiterten Optionen
        """
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                logger.warning(f"Job {job_id} nicht gefunden")
                return False
            
            old_status = job.status
            job.status = status
            
            # Zusätzliche Felder setzen
            for key, value in kwargs.items():
                if hasattr(job, key):
                    setattr(job, key, value)
            
            # Completion-Zeit setzen
            if status in [JobStatusEnum.COMPLETED.value, JobStatusEnum.FAILED.value, JobStatusEnum.TIMEOUT.value]:
                job.completed_at = datetime.utcnow()
                
                # Aus Priority Queue entfernen
                self.priority_queue.remove(job_id)
                
                # Processing History aktualisieren
                if job.verarbeitungszeit:
                    self.processing_history.append({
                        'job_id': job_id,
                        'processing_time': job.verarbeitungszeit,
                        'completed_at': job.completed_at,
                        'status': status
                    })
            
            # Metriken aktualisieren
            self._update_metrics('update', job, old_status)
            
            # Callbacks ausführen
            self._execute_callbacks(job_id, status, job)
            
            return True
    
    def get_job(self, job_id: str) -> Optional[JobStatus]:
        """Holt Job by ID"""
        with self.lock:
            return self.jobs.get(job_id)
    
    def cancel_job(self, job_id: str) -> bool:
        """Bricht Job ab"""
        with self.lock:
            job = self.jobs.get(job_id)
            if job and job.status in [JobStatusEnum.PENDING.value, JobStatusEnum.PROCESSING.value]:
                job.status = JobStatusEnum.CANCELLED.value
                job.completed_at = datetime.utcnow()
                
                # Aus Priority Queue entfernen
                self.priority_queue.remove(job_id)
                
                # Metriken aktualisieren
                self._update_metrics('cancel', job)
                
                logger.info(f"Job abgebrochen: {job_id}")
                return True
            return False
    
    def get_jobs_by_status(self, status: str, limit: int = 50) -> List[JobStatus]:
        """Holt Jobs nach Status"""
        with self.lock:
            jobs = [job for job in self.jobs.values() if job.status == status]
            jobs.sort(key=lambda j: j.created_at, reverse=True)
            return jobs[:limit]
    
    def get_recent_jobs(self, limit: int = 20) -> List[JobStatus]:
        """Holt letzte Jobs"""
        with self.lock:
            sorted_jobs = sorted(
                self.jobs.values(),
                key=lambda j: j.created_at,
                reverse=True
            )
            return sorted_jobs[:limit]
    
    def get_job_queue_info(self) -> Dict[str, Any]:
        """Info über Job-Queue"""
        with self.lock:
            queue_info = {
                'pending_count': self.priority_queue.size(),
                'next_job': None,
                'priority_distribution': {'high': 0, 'normal': 0, 'low': 0}
            }
            
            # Nächster Job
            next_job = self.priority_queue.peek()
            if next_job:
                queue_info['next_job'] = {
                    'job_id': next_job.job_id,
                    'priority': next_job.priority.value,
                    'waiting_time': (datetime.utcnow() - next_job.created_at).total_seconds()
                }
            
            # Prioritäts-Verteilung
            for job in self.jobs.values():
                if job.status == JobStatusEnum.PENDING.value:
                    queue_info['priority_distribution'][job.priority] += 1
            
            return queue_info
    
    def cleanup_old_jobs(self):
        """Entfernt alte Jobs (TTL-basiert)"""
        cutoff_time = datetime.utcnow() - timedelta(hours=self.ttl_hours)
        
        with self.lock:
            old_job_ids = [
                job_id for job_id, job in self.jobs.items()
                if job.created_at < cutoff_time 
                and job.status in [JobStatusEnum.COMPLETED.value, JobStatusEnum.FAILED.value, JobStatusEnum.TIMEOUT.value]
            ]
            
            for job_id in old_job_ids:
                old_job = self.jobs[job_id]
                del self.jobs[job_id]
                
                # Metriken aktualisieren
                self._update_metrics('cleanup', old_job)
            
            if old_job_ids:
                logger.info(f"🧹 {len(old_job_ids)} alte Jobs bereinigt")
    
    def _enforce_job_limit(self):
        """Erzwingt Job-Limit durch Entfernen ältester abgeschlossener Jobs"""
        completed_jobs = [
            (job_id, job) for job_id, job in self.jobs.items()
            if job.status in [JobStatusEnum.COMPLETED.value, JobStatusEnum.FAILED.value]
        ]
        
        # Sortiere nach Completion-Zeit
        completed_jobs.sort(key=lambda x: x[1].completed_at or datetime.min)
        
        # Entferne älteste Jobs
        jobs_to_remove = max(0, len(self.jobs) - self.max_jobs + 1)
        for job_id, job in completed_jobs[:jobs_to_remove]:
            del self.jobs[job_id]
            self._update_metrics('cleanup', job)
            
        logger.info(f"Job-Limit durchgesetzt: {jobs_to_remove} Jobs entfernt")
    
    def _update_metrics(self, operation: str, job: JobStatus, old_status: str = None):
        """Aktualisiert Metriken"""
        if not self.enable_metrics:
            return
        
        if operation == 'create':
            self.metrics.total_jobs += 1
            self.metrics.pending_jobs += 1
            self.metrics.active_jobs_count += 1
            
            # Peak Concurrent Jobs
            if self.metrics.active_jobs_count > self.metrics.peak_concurrent_jobs:
                self.metrics.peak_concurrent_jobs = self.metrics.active_jobs_count
                
        elif operation == 'update':
            # Status-Änderung
            if old_status:
                setattr(self.metrics, f'{old_status}_jobs', 
                       max(0, getattr(self.metrics, f'{old_status}_jobs', 0) - 1))
            
            setattr(self.metrics, f'{job.status}_jobs', 
                   getattr(self.metrics, f'{job.status}_jobs', 0) + 1)
            
            # Processing-Zeit Metriken
            if job.status == JobStatusEnum.COMPLETED.value and job.verarbeitungszeit:
                self.metrics.total_processing_time += job.verarbeitungszeit
                self.metrics.min_processing_time = min(self.metrics.min_processing_time, job.verarbeitungszeit)
                self.metrics.max_processing_time = max(self.metrics.max_processing_time, job.verarbeitungszeit)
            
            # Active Jobs Count
            if job.status in [JobStatusEnum.COMPLETED.value, JobStatusEnum.FAILED.value, JobStatusEnum.TIMEOUT.value]:
                self.metrics.active_jobs_count = max(0, self.metrics.active_jobs_count - 1)
        
        elif operation in ['cleanup', 'cancel']:
            if hasattr(self.metrics, f'{job.status}_jobs'):
                current_count = getattr(self.metrics, f'{job.status}_jobs', 0)
                setattr(self.metrics, f'{job.status}_jobs', max(0, current_count - 1))
            
            if operation == 'cleanup':
                self.metrics.active_jobs_count = max(0, self.metrics.active_jobs_count - 1)
        
        # Durchsatz berechnen (Jobs pro Minute)
        if len(self.processing_history) >= 2:
            recent_jobs = [h for h in self.processing_history 
                          if h['completed_at'] > datetime.utcnow() - timedelta(minutes=10)]
            if recent_jobs:
                time_span = (max(h['completed_at'] for h in recent_jobs) - 
                           min(h['completed_at'] for h in recent_jobs)).total_seconds()
                if time_span > 0:
                    self.metrics.jobs_per_minute = (len(recent_jobs) / time_span) * 60
    
    def get_stats(self) -> ServerStats:
        """Holt aktuelle Statistiken"""
        with self.lock:
            return ServerStats(
                total_jobs=self.metrics.total_jobs,
                pending_jobs=self.metrics.pending_jobs,
                processing_jobs=self.metrics.processing_jobs,
                completed_jobs=self.metrics.completed_jobs,
                failed_jobs=self.metrics.failed_jobs,
                average_processing_time=self.metrics.get_average_processing_time(),
                active_jobs_count=self.metrics.active_jobs_count,
                memory_usage=len(self.jobs)
            )
    
    def get_detailed_stats(self) -> Dict[str, Any]:
        """Erweiterte Statistiken"""
        with self.lock:
            stats = self.get_stats().model_dump()
            
            # Zusätzliche Metriken
            stats.update({
                'timeout_jobs': self.metrics.timeout_jobs,
                'cancelled_jobs': self.metrics.cancelled_jobs,
                'min_processing_time': self.metrics.min_processing_time if self.metrics.min_processing_time != float('inf') else 0,
                'max_processing_time': self.metrics.max_processing_time,
                'success_rate': self.metrics.get_success_rate(),
                'jobs_per_minute': self.metrics.jobs_per_minute,
                'peak_concurrent_jobs': self.metrics.peak_concurrent_jobs,
                'queue_info': self.get_job_queue_info()
            })
            
            return stats
    
    def add_job_callback(self, job_id: str, callback: Callable):
        """Fügt Callback für Job-Status-Änderungen hinzu"""
        self.job_callbacks[job_id].append(callback)
    
    def _execute_callbacks(self, job_id: str, status: str, job: JobStatus):
        """Führt Callbacks aus"""
        for callback in self.job_callbacks.get(job_id, []):
            try:
                callback(job_id, status, job)
            except Exception as e:
                logger.error(f"Callback-Fehler für Job {job_id}: {e}")
        
        # Cleanup Callbacks für abgeschlossene Jobs
        if status in [JobStatusEnum.COMPLETED.value, JobStatusEnum.FAILED.value, JobStatusEnum.TIMEOUT.value]:
            self.job_callbacks.pop(job_id, None)
    
    def shutdown(self):
        """Sauberes Herunterfahren"""
        logger.info("JobManager wird heruntergefahren...")
        self._stop_cleanup.set()
        
        # Alle pending Jobs als cancelled markieren
        with self.lock:
            for job in self.jobs.values():
                if job.status in [JobStatusEnum.PENDING.value, JobStatusEnum.PROCESSING.value]:
                    job.status = JobStatusEnum.CANCELLED.value
                    job.completed_at = datetime.utcnow()
        
        logger.info("JobManager erfolgreich heruntergefahren")

# =============================================================================
# SINGLETON PATTERN
# =============================================================================

_job_manager_instance = None

def get_job_manager(config: Dict[str, Any] = None) -> InMemoryJobManager:
    """Singleton Job Manager"""
    global _job_manager_instance
    
    if _job_manager_instance is None:
        config = config or {}
        _job_manager_instance = InMemoryJobManager(
            max_jobs=config.get('max_jobs', 1000),
            ttl_hours=config.get('ttl_hours', 2),
            cleanup_interval_minutes=config.get('cleanup_interval_minutes', 30),
            enable_metrics=config.get('enable_metrics', True)
        )
    
    return _job_manager_instance

def shutdown_job_manager():
    """Shutdown Singleton"""
    global _job_manager_instance
    if _job_manager_instance:
        _job_manager_instance.shutdown()
        _job_manager_instance = None