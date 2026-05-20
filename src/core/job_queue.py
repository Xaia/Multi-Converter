"""
Multi-Converter - Job Queue System
"""
import os
import threading
import queue
import time
from pathlib import Path
from typing import Callable, Optional, List, Dict, Any
from dataclasses import dataclass, field
from enum import Enum
from concurrent.futures import ThreadPoolExecutor, Future

from .logger import get_logger

logger = get_logger(__name__)


class JobStatus(Enum):
    """Job status enumeration."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobType(Enum):
    """Job type enumeration."""
    VIDEO = "video"
    IMAGE = "image"
    EDIT = "edit"


@dataclass
class Job:
    """Represents a conversion job."""
    id: str
    input_path: str
    job_type: JobType
    settings: Dict[str, Any]
    status: JobStatus = JobStatus.PENDING
    progress: float = 0.0
    status_message: str = ""
    output_path: Optional[str] = None
    error: Optional[str] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    cancel_requested: bool = False


@dataclass
class QueueStats:
    """Queue statistics."""
    total_jobs: int = 0
    pending_jobs: int = 0
    running_jobs: int = 0
    completed_jobs: int = 0
    skipped_jobs: int = 0
    failed_jobs: int = 0
    cancelled_jobs: int = 0


class JobQueue:
    """
    Job queue for managing conversion tasks.
    
    Features:
    - Thread-safe job management
    - Progress tracking
    - Concurrent execution with configurable workers
    - Job cancellation
    """
    
    def __init__(self, max_workers: int = 2):
        self.max_workers = max_workers
        self.jobs: Dict[str, Job] = {}
        self.job_order: List[str] = []
        self._lock = threading.Lock()
        self._executor: Optional[ThreadPoolExecutor] = None
        self._futures: Dict[str, Future] = {}
        self._running = False
        self._job_counter = 0
        
        # Callbacks
        self._on_job_started: Optional[Callable[[Job], None]] = None
        self._on_job_progress: Optional[Callable[[Job], None]] = None
        self._on_job_completed: Optional[Callable[[Job], None]] = None
        self._on_job_failed: Optional[Callable[[Job], None]] = None
        self._on_queue_completed: Optional[Callable[[], None]] = None
        
        # Converters (set externally)
        self.video_converter = None
        self.image_converter = None
        self.edit_converter = None
    
    def set_video_converter(self, converter):
        """Set the video converter instance."""
        self.video_converter = converter
    
    def set_image_converter(self, converter):
        """Set the image converter instance."""
        self.image_converter = converter

    def set_edit_converter(self, converter):
        """Set the edit tab converter instance."""
        self.edit_converter = converter
    
    def on_job_started(self, callback: Callable[[Job], None]):
        """Set callback for job started event."""
        self._on_job_started = callback
    
    def on_job_progress(self, callback: Callable[[Job], None]):
        """Set callback for job progress event."""
        self._on_job_progress = callback
    
    def on_job_completed(self, callback: Callable[[Job], None]):
        """Set callback for job completed event."""
        self._on_job_completed = callback
    
    def on_job_failed(self, callback: Callable[[Job], None]):
        """Set callback for job failed event."""
        self._on_job_failed = callback
    
    def on_queue_completed(self, callback: Callable[[], None]):
        """Set callback for queue completed event."""
        self._on_queue_completed = callback
    
    def _generate_job_id(self) -> str:
        """Generate unique job ID."""
        self._job_counter += 1
        return f"job_{self._job_counter}_{int(time.time() * 1000)}"
    
    def add_job(self, input_path: str, job_type: JobType, settings: Dict[str, Any]) -> str:
        """
        Add a job to the queue.
        
        Args:
            input_path: Path to input file
            job_type: VIDEO or IMAGE
            settings: Conversion settings
        
        Returns:
            Job ID
        """
        job_id = self._generate_job_id()
        
        job = Job(
            id=job_id,
            input_path=input_path,
            job_type=job_type,
            settings=settings.copy()
        )
        
        with self._lock:
            self.jobs[job_id] = job
            self.job_order.append(job_id)
            if self._running and self._executor is not None:
                future = self._executor.submit(self._process_job, job)
                self._futures[job_id] = future
        
        return job_id
    
    def add_jobs(self, files: List[str], job_type: JobType, settings: Dict[str, Any]) -> List[str]:
        """Add multiple jobs with the same settings."""
        job_ids = []
        for file_path in files:
            job_id = self.add_job(file_path, job_type, settings)
            job_ids.append(job_id)
        return job_ids
    
    def remove_job(self, job_id: str) -> bool:
        """Remove a pending job from the queue."""
        with self._lock:
            if job_id in self.jobs:
                job = self.jobs[job_id]
                if job.status == JobStatus.PENDING:
                    del self.jobs[job_id]
                    self.job_order.remove(job_id)
                    return True
        return False
    
    def cancel_job(self, job_id: str) -> bool:
        """Cancel a running or pending job."""
        with self._lock:
            if job_id in self.jobs:
                job = self.jobs[job_id]
                if job.status in [JobStatus.PENDING, JobStatus.RUNNING]:
                    job.cancel_requested = True

                    if job.status == JobStatus.PENDING:
                        job.status = JobStatus.CANCELLED
                        job.status_message = "Cancelled by user"
                    
                    # Cancel future if running
                    if job_id in self._futures:
                        self._futures[job_id].cancel()
                    
                    cancelled = True
                else:
                    cancelled = False
            else:
                cancelled = False
        if cancelled:
            self._check_queue_complete()
            return True
        return False
    
    def clear_completed(self):
        """Clear completed and failed jobs from the queue."""
        with self._lock:
            to_remove = [
                job_id for job_id, job in self.jobs.items()
                if job.status in [JobStatus.COMPLETED, JobStatus.SKIPPED, JobStatus.FAILED, JobStatus.CANCELLED]
            ]
            for job_id in to_remove:
                del self.jobs[job_id]
                if job_id in self.job_order:
                    self.job_order.remove(job_id)
    
    def clear_all(self):
        """Clear all jobs from the queue."""
        self.stop()
        with self._lock:
            self.jobs.clear()
            self.job_order.clear()
            self._futures.clear()
    
    def get_job(self, job_id: str) -> Optional[Job]:
        """Get job by ID."""
        return self.jobs.get(job_id)
    
    def get_all_jobs(self) -> List[Job]:
        """Get all jobs in order."""
        with self._lock:
            return [self.jobs[job_id] for job_id in self.job_order if job_id in self.jobs]
    
    def get_stats(self) -> QueueStats:
        """Get queue statistics."""
        stats = QueueStats()
        with self._lock:
            stats.total_jobs = len(self.jobs)
            for job in self.jobs.values():
                if job.status == JobStatus.PENDING:
                    stats.pending_jobs += 1
                elif job.status == JobStatus.RUNNING:
                    stats.running_jobs += 1
                elif job.status == JobStatus.COMPLETED:
                    stats.completed_jobs += 1
                elif job.status == JobStatus.SKIPPED:
                    stats.skipped_jobs += 1
                elif job.status == JobStatus.FAILED:
                    stats.failed_jobs += 1
                elif job.status == JobStatus.CANCELLED:
                    stats.cancelled_jobs += 1
        return stats
    
    def _process_job(self, job: Job):
        """Process a single job."""
        # Update status
        if job.cancel_requested:
            job.status = JobStatus.CANCELLED
            job.start_time = time.time()
            job.end_time = job.start_time
            job.status_message = "Cancelled by user"
            if self._on_job_failed:
                self._on_job_failed(job)
            self._check_queue_complete()
            return

        job.status = JobStatus.RUNNING
        job.start_time = time.time()
        job.status_message = "Starting..."

        logger.info("Starting job %s for %s", job.id, job.input_path)
        
        if self._on_job_started:
            self._on_job_started(job)
        
        def progress_callback(progress: float, message: str):
            if job.cancel_requested:
                raise RuntimeError("Cancelled by user")
            job.progress = progress
            job.status_message = message
            if self._on_job_progress:
                self._on_job_progress(job)
        
        try:
            # Select converter based on job type
            if job.job_type == JobType.VIDEO:
                if self.video_converter is None:
                    raise RuntimeError("Video converter not set")
                result = self.video_converter.convert(
                    job.input_path, 
                    job.settings,
                    progress_callback,
                    cancel_callback=lambda: job.cancel_requested,
                )
            elif job.job_type == JobType.EDIT:
                if self.edit_converter is None:
                    raise RuntimeError("Edit converter not set")
                result = self.edit_converter.convert(
                    job.input_path,
                    job.settings,
                    progress_callback,
                    cancel_callback=lambda: job.cancel_requested,
                )
            else:
                if self.image_converter is None:
                    raise RuntimeError("Image converter not set")
                result = self.image_converter.convert(
                    job.input_path,
                    job.settings,
                    progress_callback,
                    cancel_callback=lambda: job.cancel_requested,
                )
            
            # Update job with result
            job.end_time = time.time()

            if result.get("cancelled"):
                job.status = JobStatus.CANCELLED
                job.error = result.get("error", "Cancelled by user")
                job.status_message = "Cancelled by user"
                logger.info("Cancelled job %s", job.id)
                if self._on_job_failed:
                    self._on_job_failed(job)
            elif result.get("success") and result.get("skipped"):
                job.status = JobStatus.SKIPPED
                job.output_path = result.get("output_path")
                job.progress = 100
                job.status_message = result.get("message", "Skipped")
                logger.info("Skipped job %s (%s)", job.id, job.output_path)
                if self._on_job_completed:
                    self._on_job_completed(job)
            elif result.get("success"):
                job.status = JobStatus.COMPLETED
                job.output_path = result.get("output_path")
                job.progress = 100
                job.status_message = "Completed"

                logger.info("Completed job %s -> %s", job.id, job.output_path)
                
                if self._on_job_completed:
                    self._on_job_completed(job)
            else:
                job.status = JobStatus.FAILED
                job.error = result.get("error", "Unknown error")
                job.status_message = f"Failed: {job.error}"

                logger.error("Job %s failed: %s", job.id, job.error)
                
                if self._on_job_failed:
                    self._on_job_failed(job)
                    
        except Exception as e:
            job.end_time = time.time()
            if job.cancel_requested:
                job.status = JobStatus.CANCELLED
                job.error = "Cancelled by user"
                job.status_message = "Cancelled by user"
            else:
                job.status = JobStatus.FAILED
                job.error = str(e)
                job.status_message = f"Error: {e}"

            logger.exception("Unhandled exception in job %s", job.id)
            
            if self._on_job_failed:
                self._on_job_failed(job)
        
        # Check if queue is complete
        self._check_queue_complete()
    
    def _check_queue_complete(self):
        """Check if all jobs are complete."""
        stats = self.get_stats()
        if stats.pending_jobs == 0 and stats.running_jobs == 0:
            self._running = False
            if self._on_queue_completed:
                self._on_queue_completed()
    
    def start(self):
        """Start processing the queue."""
        with self._lock:
            if not self._running:
                self._running = True
                self._executor = ThreadPoolExecutor(max_workers=self.max_workers)

            # Submit all pending jobs not already submitted
            for job_id in self.job_order:
                if job_id in self._futures:
                    continue
                job = self.jobs.get(job_id)
                if job and job.status == JobStatus.PENDING and self._executor is not None:
                    future = self._executor.submit(self._process_job, job)
                    self._futures[job_id] = future
    
    def stop(self):
        """Stop processing the queue."""
        self._running = False

        with self._lock:
            for job in self.jobs.values():
                if job.status == JobStatus.PENDING:
                    job.status = JobStatus.CANCELLED
                    job.status_message = "Cancelled by user"
                    job.cancel_requested = True
                elif job.status == JobStatus.RUNNING:
                    job.cancel_requested = True

            for future in self._futures.values():
                future.cancel()

            if self._executor:
                self._executor.shutdown(wait=False)
                self._executor = None

            self._futures.clear()
    
    def is_running(self) -> bool:
        """Check if the queue is processing."""
        return self._running
    
    def get_overall_progress(self) -> float:
        """Get overall queue progress (0-100)."""
        with self._lock:
            if not self.jobs:
                return 0
            
            total_progress = sum(job.progress for job in self.jobs.values())
            return total_progress / len(self.jobs)
