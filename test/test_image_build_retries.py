import os
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "ui/staff-ui/scripts/build-with-font-retry.sh"


@pytest.mark.parametrize(
    ("attempts", "expected_status", "expected_attempts"),
    [
        ([(0, "build ok")], 0, 1),
        ([(1, "An error occurred in next/font."), (1, "next/font download failed"), (0, "build ok")], 0, 3),
        ([(1, "next/font first"), (1, "next/font second"), (1, "next/font third")], 1, 3),
        ([(23, "TypeScript failed")], 23, 1),
        ([(42, "next/font and another error")], 42, 1),
    ],
)
def test_staff_build_retry_script(tmp_path, attempts, expected_status, expected_attempts):
    bash = shutil.which("bash")
    if os.name == "nt":
        git_bash = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git/bin/bash.exe"
        if git_bash.is_file():
            bash = str(git_bash)
    if bash is None:
        pytest.skip("bash is required (Git Bash on Windows)")

    fake_build = tmp_path / "fake-build.sh"
    attempt_cases = "\n".join(
        f"    {index}) status={status}; output='{output}' ;;"
        for index, (status, output) in enumerate(attempts, start=1)
    )
    fake_build.write_text(
        f"""#!/usr/bin/env bash
count=0
if [[ -f "$FAKE_COUNT" ]]; then count=$(cat "$FAKE_COUNT"); fi
count=$((count + 1))
printf '%s' "$count" > "$FAKE_COUNT"
case "$count" in
{attempt_cases}
    *) status=90; output='unexpected attempt count' ;;
esac
printf '%s\\n' "$output"
exit "$status"
""",
        encoding="utf-8",
        newline="\n",
    )
    count_file = tmp_path / "count.txt"
    app_dir = tmp_path / "fake-ui"
    (app_dir / ".next").mkdir(parents=True)
    env = os.environ.copy()
    env.update(
        FAKE_COUNT=str(count_file),
        STAFF_UI_APP_DIR=str(app_dir),
        STAFF_UI_BUILD_RETRY_DELAY_SECONDS="0",
    )

    result = subprocess.run(
        [bash, str(SCRIPT), bash, str(fake_build)],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == expected_status
    assert int(count_file.read_text(encoding="utf-8")) == expected_attempts
    assert all(output in result.stdout for _, output in attempts)
    if expected_attempts > 1:
        assert not (app_dir / ".next").exists()


def test_place_list_retry_loops_are_scoped_and_bounded():
    celery = (ROOT / "docker/celery/Dockerfile").read_text(encoding="utf-8")
    datashare = (ROOT / "docker/ifarm-datashare/Dockerfile").read_text(encoding="utf-8")
    for dockerfile, command in (
        (celery, "python /tmp/build_ifarm_kebele_codes.py"),
        (datashare, "python -m ifarm_datashare.locations"),
    ):
        assert dockerfile.count(command) == 1
        assert "attempt=1; while :; do" in dockerfile
        assert "[ \"$attempt\" -ge 3 ]" in dockerfile
        assert "HTTP Error 503: Backend.max_conn reached" in dockerfile
        assert "sleep 10" in dockerfile
        assert "sleep 30" in dockerfile
    assert celery.index("pip install") < celery.index("attempt=1; while :; do")
    assert datashare.index("pip install") < datashare.index("attempt=1; while :; do")
