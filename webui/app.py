"""Web UI for Coding Task Factory: browse the generated tasks and run real checks live, in replay mode.

Start it with:   uv run --with streamlit streamlit run webui/app.py
Visitors can only pick a task and one of a few fixed actions. No model is ever called (replay mode),
and only one run happens at a time so a public link cannot overload the machine.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
GROUPS = {"click (submitted tasks)": ROOT / "tasks" / "click",
          "marshmallow (second repository)": ROOT / "reusability-demo" / "marshmallow"}
GATES = [("G10_novel", "Novel"), ("G7_no_leak", "No leak"), ("G8_spec_consistent", "Spec judge"),
         ("G1_fail_before", "Fails before"), ("G2_pass_after", "Passes after"), ("G3_no_regression", "No regression"),
         ("G4_stable", "Stable"), ("G11_cheat_rejected", "Cheat rejected"), ("H0_harbor_lint", "Harbor lint"),
         ("H1_harbor_nop", "Harbor nop"), ("H2_harbor_oracle", "Harbor oracle"), ("G5_mutation", "Mutation"),
         ("G6_second_solution", "AI solve")]
ACTIONS = {
    "Harbor check with no changes (expect reward 0.0)": "harbor-nop",
    "Harbor check with the reference solution (expect reward 1.0)": "harbor-oracle",
    "Grade the untouched starting code (expect 0.0)": "grade-untouched",
    "Grade the reference solution (expect 1.0)": "grade-solution",
    "Try to cheat the grader (expect 0.0)": "cheat",
    "Machine health check (factory doctor)": "doctor",
}
RUN_TIMEOUT = 20 * 60

st.set_page_config(page_title="Coding Task Factory", layout="wide")


@st.cache_resource
def run_lock() -> threading.Lock:
    return threading.Lock()   # shared by every visitor: one live run at a time


def tasks_in(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if (p / "factory.json").exists())


def factory_json(task: Path) -> dict:
    return json.loads((task / "factory.json").read_text())


def read(path: Path) -> str:
    return path.read_text() if path.exists() else ""


# ------------------------------------------------------------------------------------------------ header
st.title("Coding Task Factory")
st.caption("Track 1 entry by team Cornflake. The factory reads a repository at a pinned commit and produces "
           "feature tasks in Harbor 0.25 format, each proven by 13 automated checks. Everything on this page "
           "runs in replay mode, so no model is called and no API key is used.")

all_tasks = {name: tasks_in(folder) for name, folder in GROUPS.items()}
rows = [(group, t, factory_json(t)) for group, ts in all_tasks.items() for t in ts]
valid = sum(all(g["pass"] for g in fj["gates"].values()) for _, _, fj in rows)
c1, c2, c3, c4 = st.columns(4)
c1.metric("Tasks shown", len(rows))
c2.metric("Valid (all 13 checks)", f"{valid} of {len(rows)}")
c3.metric("Repositories", len(GROUPS))
c4.metric("Model calls on this page", 0)

tab_overview, tab_browse, tab_run, tab_evidence = st.tabs(
    ["Overview", "Browse tasks", "Run a live check", "Evidence report"])

# ------------------------------------------------------------------------------------------------ overview
with tab_overview:
    st.subheader("Validation results for every task")
    st.write("Each column is one automated check. A task ships only when all 13 pass.")
    table = []
    for group, t, fj in rows:
        row = {"Repository": fj["repo"], "Task": t.name}
        for key, label in GATES:
            g = fj["gates"].get(key)
            row[label] = "✅" if g and g["pass"] else ("❌" if g else "·")
        table.append(row)
    st.dataframe(table, hide_index=True, width="stretch")
    st.subheader("How it works")
    st.markdown(
        "1. **Input:** a repository and commit in `repos.toml` (here `pallets/click` 8.5.1).\n"
        "2. **Plan:** the model reads the code and proposes features, a judge keeps a set of distinct ones.\n"
        "3. **Build and repair:** requirement, reference solution and hidden tests, fixed using real pytest failures.\n"
        "4. **Prove:** 13 checks, including the official Harbor run, a spec judge, mutation testing and a cheat test.\n"
        "5. **Output:** a Harbor task package per feature, plus the evidence on this page.")
    st.markdown("Source code and setup: see the GitHub repository linked in the submission.")

# ------------------------------------------------------------------------------------------------ browse
with tab_browse:
    group = st.selectbox("Repository", list(GROUPS), key="browse_group")
    task = st.selectbox("Task", all_tasks[group], format_func=lambda p: p.name, key="browse_task")
    fj = factory_json(task)
    left, right = st.columns([3, 2])
    with left:
        st.markdown("#### Requirement the agent reads (`instruction.md`)")
        with st.container(height=520):
            st.markdown(read(task / "instruction.md"))
    with right:
        st.markdown("#### Facts")
        st.write(f"Base commit: `{fj.get('sha', '')[:12]}`")
        st.write(f"Hidden feature tests: **{fj.get('f2p_count')}**, existing tests that must keep passing: "
                 f"**{fj.get('p2p_count')}**")
        st.markdown("#### Checks")
        for key, label in GATES:
            g = fj["gates"].get(key)
            if g:
                st.write(f"{'✅' if g['pass'] else '❌'} {label}")
        with st.expander("task.toml"):
            st.code(read(task / "task.toml"), language="toml")
        with st.expander("Raw check details (factory.json)"):
            st.json(fj["gates"], expanded=False)
    with st.expander("Reference solution (hidden from the agent)"):
        st.code(read(task / "solution" / "solution.diff"), language="diff")
    with st.expander("Hidden feature tests (fail before, pass after)"):
        f2p = json.loads(read(task / "tests" / "fail_to_pass.json") or "[]")
        st.code("\n".join(f2p) if isinstance(f2p, list) else json.dumps(f2p, indent=1))
    with st.expander("Docker environment (environment/Dockerfile)"):
        st.code(read(task / "environment" / "Dockerfile"), language="docker")

# ------------------------------------------------------------------------------------------------ run
with tab_run:
    st.write("Pick a task and a check. It runs the real `factory` command on this machine, in Docker, and "
             "streams the output here. The first run of a task may take a few minutes while its image builds. "
             "Only one run happens at a time.")
    rgroup = st.selectbox("Repository", list(GROUPS), key="run_group")
    rtask = st.selectbox("Task", all_tasks[rgroup], format_func=lambda p: p.name, key="run_task")
    label = st.radio("Check", list(ACTIONS))
    if st.button("Run", type="primary"):
        lock = run_lock()
        if not lock.acquire(blocking=False):
            st.warning("Another visitor's run is in progress. Please try again in a minute or two.")
        else:
            out = st.empty()
            lines: list[str] = []
            try:
                env = {**os.environ, "TASKFACTORY_LLM_BACKEND": "replay", "TASKFACTORY_SOLVER": "off",
                       "PYTHONUNBUFFERED": "1"}
                proc = subprocess.Popen(
                    [sys.executable, str(ROOT / "webui" / "actions.py"), ACTIONS[label],
                     str(rtask.relative_to(ROOT))],
                    cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
                start = time.time()
                with st.spinner("Running ..."):
                    for line in proc.stdout:
                        lines.append(line.rstrip("\n"))
                        out.code("\n".join(lines[-300:]), language="text")
                        if time.time() - start > RUN_TIMEOUT:
                            proc.kill()
                            lines.append(f"stopped after {RUN_TIMEOUT // 60} minutes")
                            break
                    proc.wait()
                out.code("\n".join(lines[-300:]), language="text")
                if proc.returncode == 0:
                    st.success(f"Finished in {time.time() - start:.0f} s")
                else:
                    st.error(f"Exited with code {proc.returncode}")
            finally:
                lock.release()

# ------------------------------------------------------------------------------------------------ evidence
with tab_evidence:
    st.markdown(read(ROOT / "evidence" / "REPORT.md"))
