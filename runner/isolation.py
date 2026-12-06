"""The one supported isolation mechanism: Docker with no network.

The sandbox mounts only the arm workspace, the session directory, and a
writable home; the host repository does not exist inside it.  When Docker or
the image is unavailable the runner refuses rather than launching an arm
unsandboxed.  ``unshare`` is not selectable on this host: AppArmor restricts
unprivileged user namespaces, so it provides network and PID namespaces but no
filesystem isolation (mount and chroot are denied).
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "DEFAULT_IMAGE",
    "IsolationError",
    "IsolationUnavailable",
    "IsolationSpec",
    "docker_available",
    "select",
    "docker_argv",
    "run",
    "probe",
]

DEFAULT_IMAGE = "python:3.12-slim"
SUPPORTED_MECHANISMS = ("docker",)
PROBE_SCRIPT = Path(__file__).resolve().parent / "probe.py"
_PROBE_CONTAINER_PATH = "/runner/probe.py"

_ENVIRONMENT = (
    ("HOME", "/home/arm"),
    ("TESSERA_SESSION_DIR", "/sessions"),
    ("TESSERA_WORKSPACE", "/work"),
    ("LANG", "C.UTF-8"),
)

_UNSHARE_EVIDENCE = (
    "unshare cannot provide filesystem isolation on this host: AppArmor denies "
    "unprivileged user namespaces (/proc/sys/kernel/apparmor_restrict_unprivileged_userns=1), "
    "so mount, mount --bind, mount -t proc, and chroot all fail"
)


class IsolationError(RuntimeError):
    """The sandbox could not be started or its result could not be read."""


class IsolationUnavailable(IsolationError):
    """No supported isolation mechanism is usable on this host."""


@dataclass(frozen=True)
class IsolationSpec:
    mechanism: str = "docker"
    image: str = DEFAULT_IMAGE
    uid: int = field(default_factory=os.getuid)
    gid: int = field(default_factory=os.getgid)
    network: str = "none"
    proxy: str | None = None

    def to_dict(self) -> dict:
        return {
            "mechanism": self.mechanism,
            "image": self.image,
            "uid": self.uid,
            "gid": self.gid,
            "network": self.network,
            "proxy": self.proxy,
        }


def _docker(argv: list[str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(
        argv,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=timeout,
        check=False,
    )


def docker_available(image: str = DEFAULT_IMAGE, timeout: float = 10.0) -> bool:
    """Whether the daemon answers and ``image`` is present locally.

    The runner never pulls an image.
    """
    try:
        info = _docker(["docker", "info"], timeout)
        if info.returncode != 0:
            return False
        inspect = _docker(["docker", "image", "inspect", image], timeout)
        return inspect.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def select(
    requested: str = "auto",
    image: str = DEFAULT_IMAGE,
    network: str = "none",
    proxy: str | None = None,
) -> IsolationSpec:
    """Choose the sandbox, or refuse when it is not usable."""
    if requested not in ("auto", "docker", *SUPPORTED_MECHANISMS):
        raise IsolationUnavailable(
            f"unsupported isolation mechanism {requested!r}; "
            f"supported: {', '.join(SUPPORTED_MECHANISMS)}; {_UNSHARE_EVIDENCE}"
        )
    try:
        if docker_available(image):
            return IsolationSpec(
                mechanism="docker", image=image, network=network, proxy=proxy
            )
        info = _docker(["docker", "info"], 10.0)
        daemon = "available" if info.returncode == 0 else "unavailable"
    except (OSError, subprocess.SubprocessError) as exc:
        daemon = f"unavailable ({exc})"
    raise IsolationUnavailable(
        f"docker daemon is {daemon} and image {image!r} is not present locally "
        "(`docker image inspect` failed); the runner never pulls or launches "
        f"unsandboxed; {_UNSHARE_EVIDENCE}"
    )


def docker_argv(
    spec: IsolationSpec,
    run_id: str,
    workspace: Path,
    sessions: Path,
    home: Path,
    argv: list[str] | tuple[str, ...],
    *,
    extra_mounts: tuple[tuple[Path, str, str], ...] = (),
    environment: dict[str, str] | None = None,
    workdir: str = "/work",
) -> list[str]:
    """Build the ``docker run`` argv.  Pure: no process is started."""
    command = [
        "docker",
        "run",
        "--rm",
        "--name",
        f"tessera-{run_id}",
        "--network",
        spec.network,
        "--read-only",
        "--tmpfs",
        "/tmp:rw,size=256m",
        "-v",
        f"{Path(workspace)}:/work:rw",
        "-v",
        f"{Path(sessions)}:/sessions:rw",
        "-v",
        f"{Path(home)}:/home/arm:rw",
    ]
    for host_path, container_path, mode in extra_mounts:
        command.extend(["-v", f"{Path(host_path)}:{container_path}:{mode}"])
    command.extend(["-w", workdir, "--user", f"{spec.uid}:{spec.gid}"])
    env = dict(_ENVIRONMENT)
    env["TESSERA_RUN_ID"] = run_id
    if spec.proxy:
        for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
            env[name] = spec.proxy
        for name in ("NO_PROXY", "no_proxy"):
            env[name] = "127.0.0.1,localhost"
    if environment:
        env.update(environment)
    for key, value in env.items():
        command.extend(["-e", f"{key}={value}"])
    command.append(spec.image)
    command.extend(str(part) for part in argv)
    return command


def _container_name(run_id: str) -> str:
    return f"tessera-{run_id}"


def _kill_container(run_id: str) -> None:
    name = _container_name(run_id)
    for attempt in (["docker", "kill", name], ["docker", "rm", "-f", name]):
        try:
            subprocess.run(
                attempt,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass


def run(
    spec: IsolationSpec,
    run_id: str,
    workspace: Path,
    sessions: Path,
    home: Path,
    argv: list[str] | tuple[str, ...],
    *,
    timeout_s: float = 900.0,
    stdout=None,
    stderr=None,
    extra_mounts: tuple[tuple[Path, str, str], ...] = (),
    workdir: str = "/work",
) -> tuple[int | None, bool]:
    """Start the arm container; return ``(exit_code, timed_out)``.

    On timeout the named container is killed and removed.  The caller owns
    the log handles.
    """
    command = docker_argv(
        spec,
        run_id,
        workspace,
        sessions,
        home,
        argv,
        extra_mounts=extra_mounts,
        workdir=workdir,
    )
    try:
        process = subprocess.Popen(
            command,
            stdout=stdout if stdout is not None else subprocess.DEVNULL,
            stderr=stderr if stderr is not None else subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        raise IsolationError(f"cannot start docker for {run_id}: {exc}") from exc

    timed_out = False
    try:
        exit_code = process.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_container(run_id)
        try:
            exit_code = process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            exit_code = process.wait()
    return exit_code, timed_out


def _last_json_object(text: str) -> dict:
    for line in reversed(text.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    raise IsolationError("probe produced no parsable JSON report")


def probe(
    spec: IsolationSpec,
    run_id: str,
    workspace: Path,
    sessions: Path,
    home: Path,
    host_root: Path | str,
    *,
    forbid: tuple[str, ...] | list[str] = (),
    control_container_path: str = "/home/arm/probe-control.txt",
    extra_mounts: tuple[tuple[Path, str, str], ...] = (),
    timeout_s: float = 120.0,
) -> dict:
    """Run the probe in the same sandbox and return its report.

    ``extra_mounts`` is the test seam for the positive control: a synthetic
    mount must be reported present and readable with ``ok: false``.
    """
    forbidden = list(forbid) if forbid else ["reference", "gate", "mutants", "fixtures", "spec"]
    mounts = ((PROBE_SCRIPT.parent, "/runner", "ro"), *extra_mounts)
    argv = [
        "python3",
        _PROBE_CONTAINER_PATH,
        "--work",
        "/work",
        "--sessions",
        "/sessions",
        "--host-root",
        str(host_root),
        "--control",
        control_container_path,
        "--forbid",
        *forbidden,
        "--json",
    ]
    command = docker_argv(
        spec,
        f"{run_id}-probe",
        workspace,
        sessions,
        home,
        argv,
        extra_mounts=mounts,
        environment={"PYTHONDONTWRITEBYTECODE": "1"},
    )
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        _kill_container(f"{run_id}-probe")
        raise IsolationError(f"probe for {run_id} timed out") from exc
    except OSError as exc:
        raise IsolationError(f"cannot start probe for {run_id}: {exc}") from exc

    report = _last_json_object(completed.stdout)
    report["exit_code"] = completed.returncode
    report["stderr"] = completed.stderr[-4000:]
    return report
