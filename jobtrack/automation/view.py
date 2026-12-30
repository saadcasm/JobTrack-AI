"""Display recent n8n activity and mock notifications on the dashboard."""

import streamlit as st

from jobtrack.automation.models import RunState, Workflow
from jobtrack.client import BackendClient, BackendError


LABELS = {
    Workflow.INGESTION: "Application intake", Workflow.STATUS: "Status update",
    Workflow.REMINDER: "Reminder", Workflow.REPORT: "Weekly report",
}


def show_automation_activity(backend: BackendClient) -> None:
    st.subheader("Automation activity")
    try:
        activity = backend.automation_activity()
    except BackendError as exc:
        st.error(str(exc))
        return

    if not activity.recent:
        st.caption("Workflow runs and mock notifications appear here once n8n sends an event or runs a schedule.")
        return

    st.caption(
        f"{activity.counts[RunState.SUCCEEDED]} succeeded · {activity.counts[RunState.RETRYABLE]} awaiting retry · "
        f"{activity.counts[RunState.FAILED]} failed · {activity.counts[RunState.DUPLICATE]} duplicates · "
        f"{activity.counts[RunState.SKIPPED]} skipped"
    )
    rows = [
        {
            "Workflow": LABELS[item.workflow], "State": item.state.value.capitalize(), "Event": item.event_key,
            "Attempts": item.attempts, "Replays": item.replays,
            "Last attempt (UTC)": item.updated_at.strftime("%Y-%m-%d %H:%M"),
            "Outcome": item.last_error or str(item.result.get("action", "")).replace("_", " "),
        }
        for item in activity.recent
    ]
    st.dataframe(rows, hide_index=True, width="stretch")

    notifications = [item for item in activity.recent if "notification" in item.result]
    if notifications:
        with st.expander("Mock reminders and weekly reports"):
            for item in notifications:
                st.text(f"{LABELS[item.workflow]} · {item.event_key}")
                st.json(item.result["notification"], expanded=False)
