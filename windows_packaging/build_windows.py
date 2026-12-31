#!/usr/bin/env python3
"""Build the two Windows EXEs and assemble the files for a GitHub Release.

Example (run from a clean, committed checkout on 64-bit Windows):

    python -X utf8 windows_packaging/build_windows.py

The release directory is ``release/v<VERSION>`` and is intentionally ignored
by Git. It contains the two standalone EXEs, a ready-to-use portable ZIP, a
source ZIP made with ``git archive``, and ``SHA256SUMS.txt``.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
VENDOR = ROOT / "_vendor"
if VENDOR.is_dir():
    sys.path.insert(0, str(VENDOR))

PRODUCT_NAME = "UTAU Reclist Generator"
CHECK_NAME = "检查presamp.exe"
GENERATE_NAME = "按配置生成.exe"
# GitHub's asset upload API silently strips non-ASCII names. These ASCII
# aliases are the standalone download names; the binaries inside the portable
# ZIP and the built EXEs keep their Chinese names.
EXE_ALIASES = {
    CHECK_NAME: "Check-Presamp-Windows-x64.exe",
    GENERATE_NAME: "UTAU-Reclist-Gen-Windows-x64.exe",
}
PRESAMP_FILES = ("risku简化版presamp.ini", "risku优化版presamp.ini")
THIRD_PARTY = (
    ("highspy", "HiGHS-LICENSE.txt"),
    ("numpy", "NumPy-LICENSE.txt"),
)


def read_version() -> str:
    text = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    if not text or any(part and not part.isdigit() for part in text.split(".")):
        raise SystemExit(f"VERSION 格式无效：{text!r}")
    return text


def version_tuple(version: str) -> tuple[int, int, int, int]:
    parts = [int(part) for part in version.split(".")]
    if len(parts) == 2:
        parts.append(0)
    if len(parts) != 3:
        raise SystemExit("VERSION 应使用 主版本.次版本.修订号，例如 1.1.0")
    return (parts[0], parts[1], parts[2], 0)


def _version_info(original_filename: str, description: str, version: str) -> str:
    file_version = version_tuple(version)
    product_version = ".".join(str(item) for item in file_version[:3]) + f".{file_version[3]}"
    fields = {
        "CompanyName": "xiaobaijunya",
        "FileDescription": description,
        "FileVersion": product_version,
        "InternalName": Path(original_filename).stem,
        "OriginalFilename": original_filename,
        "ProductName": PRODUCT_NAME,
        "ProductVersion": product_version,
    }
    strings = ",\n".join(
        f"        StringStruct({ascii(key)}, {ascii(value)})"
        for key, value in fields.items()
    )
    return f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={file_version},
    prodvers={file_version},
    mask=0x3F,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0),
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '080404B0',
        [
{strings}
        ],
      )
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])]),
  ],
)
"""


def _highspy_libs_dir() -> Path | None:
    spec = importlib.util.find_spec("highspy")
    if spec is None or not spec.origin:
        raise SystemExit(
            "找不到 highspy。请执行 python -m pip install -r requirements-build.txt。"
        )
    candidate = Path(spec.origin).resolve().parent.parent / "highspy.libs"
    return candidate if candidate.is_dir() else None


def _run_pyinstaller(
    *,
    entry: Path,
    name: str,
    description: str,
    version: str,
    dist_dir: Path,
    work_dir: Path,
    optional_highspy: bool,
) -> Path:
    version_file = work_dir / f"{Path(name).stem}-version.txt"
    version_file.parent.mkdir(parents=True, exist_ok=True)
    version_file.write_text(
        _version_info(name, description, version), encoding="utf-8"
    )
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--console",
        "--name",
        name,
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir / Path(name).stem),
        "--specpath",
        str(work_dir),
        "--paths",
        str(ROOT),
        "--add-data",
        f"{ROOT / 'risku简化版presamp.ini'};.",
        "--add-data",
        f"{ROOT / 'risku优化版presamp.ini'};.",
        "--icon",
        str(TOOLS / "app.ico"),
        "--version-file",
        str(version_file),
        str(entry),
    ]
    if VENDOR.is_dir():
        command[-1:-1] = ["--paths", str(VENDOR)]
    if optional_highspy:
        # global_opt imports highspy/numpy dynamically after a sys.path change.
        # Pass the package location and Highs' sibling DLL directory explicitly.
        command[-1:-1] = [
            "--hidden-import",
            "highspy._core",
        ]
        libs_dir = _highspy_libs_dir()
        if libs_dir is not None:
            command[-1:-1] = ["--add-data", f"{libs_dir};highspy.libs"]
    print(f"\n>>> 正在构建 {name} ...", flush=True)
    completed = subprocess.run(command, cwd=ROOT)
    if completed.returncode != 0:
        raise SystemExit(f"PyInstaller 构建 {name} 失败，退出码 {completed.returncode}")
    output = dist_dir / name
    if not output.is_file():
        raise SystemExit(f"PyInstaller 未生成预期文件：{output}")
    return output


def _find_license(module_name: str) -> Path:
    module = importlib.import_module(module_name)
    site_dir = Path(module.__file__).resolve().parent.parent
    dist_info = next(site_dir.glob(f"{module_name}-*.dist-info"), None)
    if dist_info is None:
        raise SystemExit(f"找不到 {module_name} 的发行信息，无法附带许可证。")
    candidates = [
        dist_info / "licenses" / "LICENSE.txt",
        dist_info / "LICENSE.txt",
        dist_info / "licenses" / "LICENSE",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    license_files = sorted(
        path
        for path in dist_info.rglob("*")
        if path.is_file() and "license" in path.name.lower()
    )
    if not license_files:
        raise SystemExit(f"找不到 {module_name} 的许可证文件。")
    return license_files[0]


def _write_portable_zip(stage_dir: Path, zip_path: Path, root_name: str) -> None:
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(
        zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as archive:
        for path in sorted(stage_dir.rglob("*")):
            if path.is_file():
                archive.write(path, f"{root_name}/{path.relative_to(stage_dir).as_posix()}")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _assemble_portable(
    assets_dir: Path,
    exes: dict[str, Path],
    work_dir: Path,
    version: str,
) -> tuple[Path, Path]:
    root_name = f"UTAU-Reclist-Generator-v{version}"
    stage_dir = work_dir / root_name
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True)
    for exe_path in exes.values():
        shutil.copy2(exe_path, stage_dir / exe_path.name)
    shutil.copy2(TOOLS / "default_config.txt", stage_dir / "生成配置.txt")
    for presamp in PRESAMP_FILES:
        shutil.copy2(ROOT / presamp, stage_dir / presamp)
    usage_text = (TOOLS / "打包版使用说明.txt").read_text(encoding="utf-8")
    (stage_dir / "先读我-使用说明.txt").write_text(
        usage_text.replace("\r\n", "\n").replace("\n", "\r\n"),
        encoding="utf-8-sig",
        newline="",
    )
    license_dir = stage_dir / "第三方许可证"
    license_dir.mkdir()
    for module_name, filename in THIRD_PARTY:
        shutil.copy2(_find_license(module_name), license_dir / filename)

    portable_zip = assets_dir / f"UTAU-Reclist-Generator-v{version}-Windows-x64.zip"
    _write_portable_zip(stage_dir, portable_zip, root_name)
    return stage_dir, portable_zip


def _decode_console(data: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _smoke_run(exe: Path, arguments: list[str], timeout: int) -> tuple[int, str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["UTAU_RECLIST_NO_PAUSE"] = "1"
    completed = subprocess.run(
        [str(exe), *arguments],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
        timeout=timeout,
    )
    return completed.returncode, _decode_console(completed.stdout)


def _run_smoke_tests(exes: dict[str, Path]) -> None:
    print("\n>>> 正在冒烟测试编译后的 EXE（验证免 Python 运行）...", flush=True)
    code, output = _smoke_run(
        exes["check"], [str(ROOT / "risku简化版presamp.ini")], timeout=60
    )
    if code != 0 or "读取检查通过" not in output:
        raise SystemExit(f"检查presamp.exe 冒烟测试失败（退出码 {code}）：\n{output}")

    with tempfile.TemporaryDirectory(prefix="utau-reclist-exe-smoke-") as tmp:
        base = Path(tmp)
        normal_config = base / "普通生成.txt"
        normal_config.write_text(
            "\n".join(
                [
                    "预设 = simplified",
                    "字数 = 3",
                    "VV模式 = novv",
                    "排列顺序 = random",
                    "算法 = normal",
                    "搜索次数 = 2",
                    "结尾CVR当普通CV = true",
                    "输出目录 = out_normal",
                    "静默 = false",
                ]
            ),
            encoding="utf-8",
        )
        code, output = _smoke_run(exes["generate"], [str(normal_config)], timeout=120)
        report_path = base / "out_normal" / "report.json"
        if code != 0 or not report_path.is_file() or "数学最优参考" not in output:
            raise SystemExit(
                f"按配置生成.exe 普通算法冒烟测试失败（退出码 {code}）：\n{output}"
            )
        normal_report = json.loads(report_path.read_text(encoding="utf-8"))
        normal_log = (base / "out_normal" / "log.txt").read_text(encoding="utf-8")
        for marker in ("读取配置：", "运行日志：", "已生成：", "数学最优参考", "生成耗时："):
            if marker not in normal_log:
                raise SystemExit(f"普通算法的 log.txt 缺少 {marker!r}：\n{normal_log}")
        normal_oto = (base / "out_normal" / "oto.ini").read_text(encoding="utf-8")
        if (
            not normal_report.get("end_cvr_as_cv")
            or normal_report["coverage"]["end_cv"] != 0
            or any(
                line.split("=", 1)[1].split(",", 1)[0].endswith("_R")
                for line in normal_oto.splitlines()
            )
        ):
            raise SystemExit("普通算法未正确启用“结尾CVR当普通CV”或仍生成了 CV_R。")
        print(
            f"普通算法：{normal_report['total_rows']} 行；"
            f"下界 {normal_report['mathematical_reference']['rows_lower_bound']} 行"
        )

        global_config = base / "全局生成.txt"
        global_config.write_text(
            "\n".join(
                [
                    "预设 = simplified",
                    "字数 = 3",
                    "VV模式 = vv",
                    "排列顺序 = random",
                    "算法 = global",
                    "时间上限 = 12",
                    "线程数 = 4",
                    "结尾CVR当普通CV = true",
                    "输出目录 = out_global",
                    "静默 = false",
                ]
            ),
            encoding="utf-8",
        )
        code, output = _smoke_run(exes["generate"], [str(global_config)], timeout=120)
        global_report_path = base / "out_global" / "report.json"
        if code != 0 or not global_report_path.is_file() or "求解状态" not in output:
            raise SystemExit(
                f"按配置生成.exe 全局算法冒烟测试失败（退出码 {code}）：\n{output}"
            )
        global_report = json.loads(global_report_path.read_text(encoding="utf-8"))
        global_log = (base / "out_global" / "log.txt").read_text(encoding="utf-8")
        for marker in ("读取配置：", "求解上限：", "求解状态：", "生成耗时："):
            if marker not in global_log:
                raise SystemExit(f"全局算法的 log.txt 缺少 {marker!r}：\n{global_log}")
        global_oto = (base / "out_global" / "oto.ini").read_text(encoding="utf-8")
        if (
            not global_report.get("end_cvr_as_cv")
            or global_report["coverage"]["end_cv"] != 0
            or any(
                line.split("=", 1)[1].split(",", 1)[0].endswith("_R")
                for line in global_oto.splitlines()
            )
        ):
            raise SystemExit("全局算法未正确启用“结尾CVR当普通CV”或仍生成了 CV_R。")
        print(
            f"全局算法（内置 HiGHS）：{global_report['total_rows']} 行，"
            f"求解状态 {global_report.get('milp_status', '已输出')}"
        )
    print("EXE 冒烟测试通过：无需本机安装 Python 即可完成检查、普通生成和全局求解。")


def _git(args: list[str], *, capture: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=ROOT,
        check=True,
        stdout=subprocess.PIPE if capture else None,
        text=True,
        encoding="utf-8",
    )


def _create_source_zip(assets_dir: Path, version: str) -> Path:
    status = _git(["status", "--porcelain", "--untracked-files=no"]).stdout.strip()
    if status:
        raise SystemExit(
            "源码归档使用 Git 的 HEAD；请先提交全部改动（或仅在开发时加 --skip-source）。"
        )
    commit = _git(["rev-parse", "--short", "HEAD"]).stdout.strip()
    source_zip = assets_dir / f"UTAU-Reclist-Generator-v{version}-Source.zip"
    if source_zip.exists():
        source_zip.unlink()
    _git(
        [
            "archive",
            "--format=zip",
            f"--prefix=UTAU-Reclist-Generator-v{version}-Source/",
            "-o",
            str(source_zip),
            "HEAD",
        ],
        capture=False,
    )
    print(f"源码归档：{source_zip.name}（提交 {commit}）")
    return source_zip


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=read_version(), help="默认读取根目录 VERSION")
    parser.add_argument("--skip-smoke", action="store_true", help="跳过编译后 EXE 冒烟测试")
    parser.add_argument("--skip-source", action="store_true", help="不生成 Git 源码归档")
    parser.add_argument(
        "--keep-build",
        action="store_true",
        help="保留临时构建目录以便排查 PyInstaller 问题",
    )
    args = parser.parse_args(argv)
    if os.name != "nt":
        raise SystemExit("Windows EXE 只能在 Windows 上构建。")
    version = args.version
    version_tuple(version)
    if not (TOOLS / "app.ico").is_file():
        raise SystemExit("缺少 windows_packaging/app.ico。")
    if args.skip_source:
        status = _git(["status", "--porcelain", "--untracked-files=no"]).stdout.strip()
        if status:
            print("提示：工作区有未提交改动，--skip-source 只用于开发验证。", flush=True)

    assets_dir = ROOT / "release" / f"v{version}"
    if assets_dir.exists():
        shutil.rmtree(assets_dir)
    assets_dir.mkdir(parents=True)
    temp_root = Path(tempfile.mkdtemp(prefix="utau-reclist-build-"))
    try:
        dist_dir = temp_root / "dist"
        work_dir = temp_root / "work"
        dist_dir.mkdir()
        work_dir.mkdir()
        check_exe = _run_pyinstaller(
            entry=TOOLS / "entry_check_presamp.py",
            name=CHECK_NAME,
            description="presamp.ini 配置检查器",
            version=version,
            dist_dir=dist_dir,
            work_dir=work_dir,
            optional_highspy=False,
        )
        generate_exe = _run_pyinstaller(
            entry=TOOLS / "entry_run_config.py",
            name=GENERATE_NAME,
            description="UTAU CVVC 录音表生成器",
            version=version,
            dist_dir=dist_dir,
            work_dir=work_dir,
            optional_highspy=True,
        )
        exes = {"check": check_exe, "generate": generate_exe}
        if not args.skip_smoke:
            _run_smoke_tests(exes)

        for exe in exes.values():
            shutil.copy2(exe, assets_dir / exe.name)
            shutil.copy2(exe, assets_dir / EXE_ALIASES[exe.name])
        _stage_dir, portable_zip = _assemble_portable(
            assets_dir, exes, work_dir, version
        )
        asset_files: list[Path] = [
            assets_dir / EXE_ALIASES[CHECK_NAME],
            assets_dir / EXE_ALIASES[GENERATE_NAME],
            portable_zip,
        ]
        if not args.skip_source:
            asset_files.append(_create_source_zip(assets_dir, version))
        checksum_files = [
            *asset_files,
            assets_dir / CHECK_NAME,
            assets_dir / GENERATE_NAME,
        ]
        checksum_path = assets_dir / "SHA256SUMS.txt"
        checksum_path.write_text(
            "\n".join(f"{_sha256(path)}  {path.name}" for path in checksum_files) + "\n",
            encoding="utf-8",
        )
        print("\n>>> 发布文件已生成：")
        for path in [checksum_path, assets_dir / GENERATE_NAME, assets_dir / CHECK_NAME]:
            print(f"{path}  ({path.stat().st_size / 1024 / 1024:.2f} MiB)")
        print(f"目录：{assets_dir}")
    finally:
        if args.keep_build:
            print(f"保留构建目录：{temp_root}")
        else:
            shutil.rmtree(temp_root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
