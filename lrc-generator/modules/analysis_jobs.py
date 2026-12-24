"""One background analysis per app, independent of Streamlit page reruns."""
from __future__ import annotations

import copy
import logging
import time
import uuid
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Event, Lock, Thread

from config import Settings
from modules import pipeline
from modules.common import PipelineError
from modules.lrc_writer import write_outputs


@dataclass(frozen=True)
class AnalysisStatus:
    running: bool = True
    percent: int = 0
    message: str = "분석 준비"
    started_at: float = 0
    error: str = ""


class AnalysisJob:
    def __init__(self, output_dir: Path):
        self.run_id = uuid.uuid4().hex[:10]
        self.output_dir = output_dir
        self.done = Event()
        self._lock = Lock()
        self._status = AnalysisStatus(started_at=time.monotonic())

    def snapshot(self) -> AnalysisStatus:
        with self._lock:
            return self._status

    def progress(self, percent: int, message: str):
        with self._lock:
            # 100% is reserved for successfully saving the analysis result.
            self._status = replace(self._status, percent=max(0, min(99, int(percent))),
                                   message=message)

    def run(self, source: str, lyrics: str, settings: Settings, upload_path: Path | None,
            metadata: dict | None, input_info: dict | None, parent_run_id: str | None):
        error = ""
        try:
            result = pipeline.run_pipeline(source, lyrics, settings, metadata=metadata,
                                           progress=self.progress)
            result["analysis_input"] = {**(input_info or {}), "lyrics": lyrics}
            if parent_run_id:
                result["reanalysis_of"] = parent_run_id
            self.progress(99, "분석 결과 저장")
            write_outputs(result, self.output_dir, self.run_id)
        except Exception as exc:
            logging.getLogger(__name__).exception("LRC analysis failed")
            error = str(exc) or "분석 중 오류가 발생했습니다. 다시 시도하세요."
        finally:
            if upload_path is not None:
                try:
                    upload_path.unlink(missing_ok=True)
                except OSError:
                    logging.getLogger(__name__).warning("Could not remove temporary upload")
            with self._lock:
                self._status = replace(self._status, running=False, error=error,
                                       percent=self._status.percent if error else 100,
                                       message="분석 실패" if error else "분석 완료")
            self.done.set()


class AnalysisRunner:
    def __init__(self, root: Path):
        self.root = root
        self._lock = Lock()
        self._job: AnalysisJob | None = None

    def current(self) -> AnalysisJob | None:
        with self._lock:
            return self._job

    def start(self, source: str, lyrics: str, settings: Settings,
              upload_path: Path | None = None, *, metadata: dict | None = None,
              input_info: dict | None = None, parent_run_id: str | None = None) -> AnalysisJob:
        with self._lock:
            if self._job and self._job.snapshot().running:
                raise PipelineError("분석이 이미 진행 중입니다. 위의 진행 상황을 확인하세요.")
            job = AnalysisJob(self.root / "output")
            worker = Thread(target=job.run, args=(source, lyrics, settings, upload_path,
                            copy.deepcopy(metadata), copy.deepcopy(input_info), parent_run_id),
                            name=f"lrc-analysis-{job.run_id}", daemon=True)
            worker.start()
            self._job = job
            return job


_runners: dict[Path, AnalysisRunner] = {}
_runners_lock = Lock()


def get_analysis_runner(root: Path) -> AnalysisRunner:
    root = root.resolve()
    with _runners_lock:
        if root not in _runners:
            _runners[root] = AnalysisRunner(root)
        return _runners[root]
