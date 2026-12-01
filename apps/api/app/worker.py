from __future__ import annotations

import json
import multiprocessing
import os
import queue
import shutil
import signal
import threading
import traceback
from datetime import timedelta
from pathlib import Path

from app.config import JOB_TIMEOUT_SECONDS, RETAIN_SECONDS
from app.convert_images import convert_images, convert_images_to_pdf
from app.convert_pdf import ConvertError, convert_pdf
from app.convert_ppt import convert_pdf_images, convert_ppt, convert_ppt_to_pdf, convert_word_to_pdf
from app.db import expire_due, get_job, iso, job_dir, list_by_status, update_job, utcnow

_queue: queue.Queue[str] = queue.Queue()
_started = False
_start_lock = threading.Lock()


def enqueue(job_id: str) -> None:
    _queue.put(job_id)


def conversion_process(kind: str, root: str, output: str, job_id: str, result_file: str, options_json: str) -> None:
    try:
        os.setsid()
    except OSError:
        pass
    destination = Path(result_file)
    try:
        summary = _convert(kind, Path(root), Path(output), job_id, json.loads(options_json or "{}"))
        destination.write_text(json.dumps({"ok": True, "summary": summary}, ensure_ascii=False), encoding="utf-8")
    except ConvertError as error:
        destination.write_text(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False), encoding="utf-8")
    except Exception:
        traceback.print_exc()
        destination.write_text(
            json.dumps({"ok": False, "error": "转换失败，请换一个文件再试"}, ensure_ascii=False),
            encoding="utf-8",
        )


def _convert(kind: str, root: Path, output: Path, job_id: str, options: dict) -> dict:
    inputs = sorted(path for path in (root / "input").iterdir() if path.is_file())
    if not inputs:
        raise ConvertError("没有收到文件")
    if kind == "pdf_to_docx":
        return convert_pdf(inputs[0], output / "result.docx", options)
    if kind == "ppt_to_images":
        return convert_ppt(inputs[0], output, job_id, options)
    if kind == "images_to_pptx":
        names_path = root / "names.json"
        names = json.loads(names_path.read_text(encoding="utf-8")) if names_path.is_file() else []
        return convert_images(inputs, output / "result.pptx", names, options)
    if kind == "word_to_pdf":
        return convert_word_to_pdf(inputs[0], output / "result.pdf")
    if kind == "ppt_to_pdf":
        return convert_ppt_to_pdf(inputs[0], output / "result.pdf", options)
    if kind == "pdf_to_images":
        return convert_pdf_images(inputs[0], output, job_id, options)
    if kind == "images_to_pdf":
        return convert_images_to_pdf(inputs, output / "result.pdf")
    raise ConvertError("不支持的转换类型")


_processes: dict[str, multiprocessing.Process] = {}
_proc_lock = threading.Lock()


def _stop_process(process: multiprocessing.Process) -> None:
    if not process.pid:
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        process.kill()
    process.join(5)


def _run(job_id: str) -> None:
    job = get_job(job_id)
    if job is None or job["status"] != "queued":
        return
    root = job_dir(job_id)
    output = root / "output"
    output.mkdir(parents=True, exist_ok=True)
    update_job(job_id, status="running", progress=15)
    result_file = root / "result.json"
    options = json.dumps(job.get("options") or {}, ensure_ascii=False)
    process = multiprocessing.Process(
        target=conversion_process,
        args=(job["type"], str(root), str(output), job_id, str(result_file), options),
    )
    with _proc_lock:
        _processes[job_id] = process
    process.start()
    process.join(JOB_TIMEOUT_SECONDS)
    with _proc_lock:
        _processes.pop(job_id, None)
    latest = get_job(job_id)
    if latest is None or latest["status"] == "cancelled":
        return
    if process.is_alive():
        _stop_process(process)
        update_job(job_id, status="failed", progress=100, error="转换超过 3 分钟，已停止")
        return
    if not result_file.is_file():
        update_job(job_id, status="failed", progress=100, error="转换失败，请换一个文件再试")
        return
    payload = json.loads(result_file.read_text(encoding="utf-8"))
    latest = get_job(job_id)
    if latest is None or latest["status"] != "running":
        return
    if not payload.get("ok"):
        update_job(job_id, status="failed", progress=100, error=payload.get("error") or "转换失败")
        return
    update_job(
        job_id,
        status="succeeded",
        progress=100,
        error=None,
        summary=payload["summary"],
        expires_at=iso(utcnow() + timedelta(seconds=RETAIN_SECONDS)),
    )


def _loop() -> None:
    while True:
        job_id = _queue.get()
        try:
            _run(job_id)
        except Exception:
            traceback.print_exc()
            latest = get_job(job_id)
            if latest is None or latest["status"] != "cancelled":
                update_job(job_id, status="failed", progress=100, error="转换失败，请换一个文件再试")
        finally:
            _queue.task_done()


def _cleanup_loop() -> None:
    while True:
        try:
            for job_id in expire_due():
                shutil.rmtree(job_dir(job_id), ignore_errors=True)
        except Exception:
            traceback.print_exc()
        threading.Event().wait(30)


def purge_files(job_id: str) -> None:
    shutil.rmtree(job_dir(job_id), ignore_errors=True)
    update_job(job_id, status="expired", error="文件已在下载后删除")


def cancel_job(job_id: str) -> None:
    job = get_job(job_id)
    if job is None:
        raise KeyError(job_id)
    if job["status"] not in {"queued", "running"}:
        raise RuntimeError("这个任务已经结束")
    update_job(job_id, status="cancelled", progress=100, error="已取消")
    with _proc_lock:
        process = _processes.get(job_id)
    if process is not None and process.is_alive():
        _stop_process(process)
    shutil.rmtree(job_dir(job_id), ignore_errors=True)


def start_worker() -> None:
    global _started
    with _start_lock:
        if _started:
            return
        _started = True
        multiprocessing.set_start_method("spawn", force=True)
        for job in list_by_status("running"):
            update_job(job["id"], status="failed", progress=100, error="服务重启了，请重新转换")
            shutil.rmtree(job_dir(job["id"]), ignore_errors=True)
        for job in list_by_status("cancelled"):
            shutil.rmtree(job_dir(job["id"]), ignore_errors=True)
        for job in list_by_status("queued"):
            enqueue(job["id"])
        threading.Thread(target=_loop, name="convert-worker", daemon=False).start()
        threading.Thread(target=_cleanup_loop, name="convert-cleanup", daemon=True).start()
