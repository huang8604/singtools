from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from flask import Flask, abort, flash, redirect, render_template, request, send_file, url_for
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
PROJECTS_DIR = DATA_DIR / "projects"
PROJECTS_JSON = DATA_DIR / "projects.json"
HISTORY_JSON = DATA_DIR / "history.json"
APKSIGNER_JAR = BASE_DIR / "apksigner.jar"
ID_PATTERN = re.compile(r"[^A-Za-z0-9_-]+")
MAX_UPLOAD_SIZE = 2 * 1024 * 1024 * 1024

app = Flask(__name__)
app.secret_key = os.environ.get("APK_SIGNER_SECRET", "apk-signer-local-secret")
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_SIZE


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def slugify(value: str, fallback: str) -> str:
    value = ID_PATTERN.sub("-", value.strip()).strip("-_").lower()
    return value or fallback


def unique_id(base: str, existing: set[str]) -> str:
    candidate = base
    index = 2
    while candidate in existing:
        candidate = f"{base}-{index}"
        index += 1
    return candidate


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return default


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(path)


def read_text(path: Path) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.strip() + "\n", encoding="utf-8")


def load_projects() -> Dict[str, Any]:
    return read_json(PROJECTS_JSON, {"projects": []})


def save_projects(data: Dict[str, Any]) -> None:
    write_json(PROJECTS_JSON, data)


def load_history() -> Dict[str, Any]:
    return read_json(HISTORY_JSON, {"items": []})


def save_history(data: Dict[str, Any]) -> None:
    write_json(HISTORY_JSON, data)


def project_path(project_id: str) -> Path:
    return PROJECTS_DIR / project_id


def key_path(project_id: str, key_id: str) -> Path:
    return project_path(project_id) / "keys" / key_id


def find_project(project_id: str) -> Optional[Dict[str, Any]]:
    for project in load_projects()["projects"]:
        if project["id"] == project_id:
            return project
    return None


def find_key(project: Dict[str, Any], key_id: str) -> Optional[Dict[str, Any]]:
    for key in project.get("keys", []):
        if key["id"] == key_id:
            return key
    return None


def sorted_projects() -> List[Dict[str, Any]]:
    data = load_projects()
    for project in data["projects"]:
        project["description"] = read_text(project_path(project["id"]) / "readme.txt")
        for key in project.get("keys", []):
            key["description"] = read_text(key_path(project["id"], key["id"]) / "readme.txt")
    return sorted(data["projects"], key=lambda item: item["name"].lower())


def history_items() -> List[Dict[str, Any]]:
    projects = {project["id"]: project for project in load_projects()["projects"]}
    items = load_history()["items"]
    for item in items:
        project = projects.get(item["project_id"])
        key = find_key(project, item["key_id"]) if project else None
        item["project_name"] = project["name"] if project else item["project_id"]
        item["key_name"] = key["name"] if key else item["key_id"]
        item["input_exists"] = bool(item.get("input_path") and safe_data_path(item["input_path"]).exists())
        item["output_exists"] = bool(item.get("output_path") and safe_data_path(item["output_path"]).exists())
    return sorted(items, key=lambda item: item.get("created_at", ""), reverse=True)


def safe_data_path(relative_path: str) -> Path:
    path = (BASE_DIR / relative_path).resolve()
    data_root = DATA_DIR.resolve()
    if path != data_root and data_root not in path.parents:
        abort(404)
    return path


def relative_to_base(path: Path) -> str:
    return path.resolve().relative_to(BASE_DIR).as_posix()


def init_storage() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    PROJECTS_DIR.mkdir(exist_ok=True)
    if not PROJECTS_JSON.exists():
        write_json(PROJECTS_JSON, {"projects": []})
        import_legacy_projects()
    if not HISTORY_JSON.exists():
        write_json(HISTORY_JSON, {"items": []})


def import_legacy_projects() -> None:
    data = load_projects()
    existing = {project["id"] for project in data["projects"]}
    skip_names = {".claude", ".git", "data", "templates", "static", "__pycache__"}
    for directory in BASE_DIR.iterdir():
        if not directory.is_dir() or directory.name in skip_names:
            continue
        pk8 = directory / "platform.pk8"
        pem = directory / "platform.x509.pem"
        if not pk8.exists() or not pem.exists():
            continue
        project_id = unique_id(slugify(directory.name, "project"), existing)
        existing.add(project_id)
        destination = project_path(project_id)
        default_key_path = key_path(project_id, "default")
        default_key_path.mkdir(parents=True, exist_ok=True)
        shutil.copy2(pk8, default_key_path / "platform.pk8")
        shutil.copy2(pem, default_key_path / "platform.x509.pem")
        description = read_text(directory / "readme.txt") or f"{directory.name} 项目"
        write_text(destination / "readme.txt", description)
        write_text(default_key_path / "readme.txt", f"从 {directory.name} 导入的默认签名密钥")
        data["projects"].append(
            {
                "id": project_id,
                "name": directory.name,
                "created_at": now_text(),
                "keys": [
                    {
                        "id": "default",
                        "name": "默认密钥",
                        "created_at": now_text(),
                    }
                ],
            }
        )
    save_projects(data)


def allowed_upload(filename: str, suffix: str) -> bool:
    return filename.lower().endswith(suffix)


def history_references_project(project_id: str) -> bool:
    return any(item["project_id"] == project_id for item in load_history()["items"])


def history_references_key(project_id: str, key_id: str) -> bool:
    return any(
        item["project_id"] == project_id and item["key_id"] == key_id
        for item in load_history()["items"]
    )


def key_choices() -> Dict[str, List[Dict[str, str]]]:
    choices: Dict[str, List[Dict[str, str]]] = {}
    for project in sorted_projects():
        choices[project["id"]] = [
            {
                "id": key["id"],
                "name": key["name"],
                "description": key.get("description", ""),
            }
            for key in project.get("keys", [])
        ]
    return choices


def save_uploaded_file(file_storage: Any, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    file_storage.save(target)


@app.before_request
def ensure_storage() -> None:
    init_storage()


@app.route("/")
def index():
    projects = sorted_projects()
    selected_project = request.args.get("project_id") or (projects[0]["id"] if projects else "")
    return render_template(
        "index.html",
        projects=projects,
        selected_project=selected_project,
        key_choices=key_choices(),
    )


@app.post("/sign")
def sign_apk():
    project_id = request.form.get("project_id", "")
    key_id = request.form.get("key_id", "")
    output_name = request.form.get("output_name", "").strip()
    apk_file = request.files.get("apk_file")

    project = find_project(project_id)
    if not project:
        flash("请选择有效项目", "error")
        return redirect(url_for("index"))
    key = find_key(project, key_id)
    if not key:
        flash("请选择有效密钥", "error")
        return redirect(url_for("index", project_id=project_id))
    if not apk_file or not apk_file.filename:
        flash("请选择需要签名的 APK 文件", "error")
        return redirect(url_for("index", project_id=project_id))
    if not allowed_upload(apk_file.filename, ".apk"):
        flash("只能上传 .apk 文件", "error")
        return redirect(url_for("index", project_id=project_id))

    history_id = uuid.uuid4().hex
    safe_original_name = secure_filename(apk_file.filename) or "input.apk"
    input_path = project_path(project_id) / "uploads" / f"{history_id}_input.apk"
    if output_name:
        safe_output_name = secure_filename(output_name)
        if not safe_output_name.lower().endswith(".apk"):
            safe_output_name += ".apk"
    else:
        stem = Path(safe_original_name).stem or "signed"
        safe_output_name = f"{stem}_signed.apk"
    output_path = project_path(project_id) / "signed" / f"{history_id}_{safe_output_name}"
    key_dir = key_path(project_id, key_id)

    save_uploaded_file(apk_file, input_path)
    command = [
        "java",
        "-jar",
        str(APKSIGNER_JAR),
        "sign",
        "-key",
        str(key_dir / "platform.pk8"),
        "-cert",
        str(key_dir / "platform.x509.pem"),
        "--in",
        str(input_path),
        "--out",
        str(output_path),
    ]

    status = "success"
    error = ""
    try:
        result = subprocess.run(
            command,
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        if result.returncode != 0:
            status = "failed"
            error = (result.stderr or result.stdout or "签名命令执行失败").strip()
            if output_path.exists():
                output_path.unlink()
    except subprocess.TimeoutExpired:
        status = "failed"
        error = "签名超时，请检查 APK 文件或密钥"
        if output_path.exists():
            output_path.unlink()

    history = load_history()
    history["items"].append(
        {
            "id": history_id,
            "project_id": project_id,
            "key_id": key_id,
            "original_name": apk_file.filename,
            "output_name": safe_output_name,
            "input_path": relative_to_base(input_path),
            "output_path": relative_to_base(output_path) if output_path.exists() else "",
            "status": status,
            "error": error,
            "created_at": now_text(),
        }
    )
    save_history(history)

    if status == "success":
        flash("签名完成，可以在历史记录中下载签名后的 APK", "success")
    else:
        flash(f"签名失败：{error}", "error")
    return redirect(url_for("history"))


@app.route("/projects")
def projects():
    return render_template("projects.html", projects=sorted_projects())


@app.post("/projects")
def create_project():
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    if not name:
        flash("项目名称不能为空", "error")
        return redirect(url_for("projects"))

    data = load_projects()
    existing = {project["id"] for project in data["projects"]}
    project_id = unique_id(slugify(name, "project"), existing)
    project_dir = project_path(project_id)
    (project_dir / "keys").mkdir(parents=True, exist_ok=True)
    (project_dir / "uploads").mkdir(exist_ok=True)
    (project_dir / "signed").mkdir(exist_ok=True)
    write_text(project_dir / "readme.txt", description or f"{name} 项目")
    data["projects"].append({"id": project_id, "name": name, "created_at": now_text(), "keys": []})
    save_projects(data)
    flash("项目已新增", "success")
    return redirect(url_for("projects"))


@app.post("/projects/<project_id>/delete")
def delete_project(project_id: str):
    data = load_projects()
    project = find_project(project_id)
    if not project:
        flash("项目不存在", "error")
        return redirect(url_for("projects"))
    if history_references_project(project_id):
        flash("该项目已有签名历史，请先删除相关历史记录", "error")
        return redirect(url_for("projects"))
    data["projects"] = [item for item in data["projects"] if item["id"] != project_id]
    save_projects(data)
    shutil.rmtree(project_path(project_id), ignore_errors=True)
    flash("项目已删除", "success")
    return redirect(url_for("projects"))


@app.route("/keys")
def keys():
    projects = sorted_projects()
    selected_project = request.args.get("project_id") or (projects[0]["id"] if projects else "")
    return render_template("keys.html", projects=projects, selected_project=selected_project)


@app.post("/keys")
def create_key():
    project_id = request.form.get("project_id", "")
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    pk8_file = request.files.get("pk8_file")
    pem_file = request.files.get("pem_file")

    data = load_projects()
    project = next((item for item in data["projects"] if item["id"] == project_id), None)
    if not project:
        flash("请选择有效项目", "error")
        return redirect(url_for("keys"))
    if not name:
        flash("密钥名称不能为空", "error")
        return redirect(url_for("keys", project_id=project_id))
    if not pk8_file or not pk8_file.filename or not allowed_upload(pk8_file.filename, ".pk8"):
        flash("请上传 .pk8 私钥文件", "error")
        return redirect(url_for("keys", project_id=project_id))
    if not pem_file or not pem_file.filename or not allowed_upload(pem_file.filename, ".pem"):
        flash("请上传 .pem 证书文件", "error")
        return redirect(url_for("keys", project_id=project_id))

    existing = {key["id"] for key in project.get("keys", [])}
    key_id = unique_id(slugify(name, "key"), existing)
    destination = key_path(project_id, key_id)
    destination.mkdir(parents=True, exist_ok=True)
    save_uploaded_file(pk8_file, destination / "platform.pk8")
    save_uploaded_file(pem_file, destination / "platform.x509.pem")
    write_text(destination / "readme.txt", description or name)
    project.setdefault("keys", []).append({"id": key_id, "name": name, "created_at": now_text()})
    save_projects(data)
    flash("密钥已新增", "success")
    return redirect(url_for("keys", project_id=project_id))


@app.post("/keys/<project_id>/<key_id>/delete")
def delete_key(project_id: str, key_id: str):
    data = load_projects()
    project = next((item for item in data["projects"] if item["id"] == project_id), None)
    if not project or not find_key(project, key_id):
        flash("密钥不存在", "error")
        return redirect(url_for("keys"))
    if history_references_key(project_id, key_id):
        flash("该密钥已有签名历史，请先删除相关历史记录", "error")
        return redirect(url_for("keys", project_id=project_id))
    project["keys"] = [item for item in project.get("keys", []) if item["id"] != key_id]
    save_projects(data)
    shutil.rmtree(key_path(project_id, key_id), ignore_errors=True)
    flash("密钥已删除", "success")
    return redirect(url_for("keys", project_id=project_id))


@app.route("/history")
def history():
    return render_template("history.html", items=history_items())


def find_history_item(history_id: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    data = load_history()
    for item in data["items"]:
        if item["id"] == history_id:
            return data, item
    abort(404)


@app.route("/download/<history_id>/<kind>")
def download(history_id: str, kind: str):
    _, item = find_history_item(history_id)
    if kind == "input":
        path_text = item.get("input_path")
        download_name = item.get("original_name") or "input.apk"
    elif kind == "output":
        path_text = item.get("output_path")
        download_name = item.get("output_name") or "signed.apk"
    else:
        abort(404)
    if not path_text:
        abort(404)
    path = safe_data_path(path_text)
    if not path.exists():
        abort(404)
    return send_file(path, as_attachment=True, download_name=download_name)


@app.post("/history/<history_id>/delete")
def delete_history(history_id: str):
    data, item = find_history_item(history_id)
    for key in ("input_path", "output_path"):
        if item.get(key):
            path = safe_data_path(item[key])
            if path.exists():
                path.unlink()
    data["items"] = [entry for entry in data["items"] if entry["id"] != history_id]
    save_history(data)
    flash("历史记录已删除", "success")
    return redirect(url_for("history"))


@app.template_filter("short_id")
def short_id(value: str) -> str:
    return value[:8]


if __name__ == "__main__":
    init_storage()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
