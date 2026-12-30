"""Dashboard metrics and charts for the Streamlit interface."""

from datetime import date

import altair as alt
import streamlit as st

from jobtrack.models import Status


STATUS_COLORS = {
    Status.SAVED: "#64748B",
    Status.APPLIED: "#4F46E5",
    Status.INTERVIEWING: "#0E7490",
    Status.OFFER: "#15803D",
    Status.REJECTED: "#BE4343",
    Status.WITHDRAWN: "#7C3AED",
}


def show_dashboard(counts: dict[Status, int], weekly: dict[date, int]) -> None:
    total, active, offers, closed, current_week = st.columns(5)
    total.metric("Total tracked", sum(counts.values()), border=True)
    active.metric(
        "In progress", counts[Status.APPLIED] + counts[Status.INTERVIEWING],
        help="Applied and interviewing", border=True,
    )
    offers.metric("Offers", counts[Status.OFFER], border=True)
    closed.metric(
        "Closed", counts[Status.REJECTED] + counts[Status.WITHDRAWN],
        help="Rejected and withdrawn", border=True,
    )
    current_week.metric("Applied this week", weekly[max(weekly)], border=True, help="Since Monday")

    status_panel, weekly_panel = st.columns([1, 1.65])
    with status_panel.container(border=True):
        st.subheader("Applications by status")
        st.caption("Current status across all tracked roles")
        st.altair_chart(_status_chart(counts), theme=None, width="stretch")
    with weekly_panel.container(border=True):
        st.subheader("Weekly submissions")
        st.caption("Last eight weeks by recorded submission date · weeks start Monday")
        st.altair_chart(_weekly_chart(weekly), theme=None, width="stretch")


def _status_chart(counts: dict[Status, int]) -> alt.Chart:
    labels = [status.value for status in Status]
    data = alt.Data(values=[{"Status": status.value, "Applications": counts[status]} for status in Status])
    return (
        alt.Chart(data)
        .mark_bar(cornerRadiusEnd=4, size=17)
        .encode(
            x=alt.X("Applications:Q", title=None, axis=alt.Axis(tickMinStep=1), scale=alt.Scale(domainMin=0, domainMax=max(1, max(counts.values())))),
            y=alt.Y("Status:N", title=None, sort=labels, axis=alt.Axis(labelPadding=10)),
            color=alt.Color("Status:N", scale=alt.Scale(domain=labels, range=list(STATUS_COLORS.values())), legend=None),
            tooltip=["Status:N", "Applications:Q"],
        )
        .properties(height=220)
        .configure_view(stroke=None)
        .configure_axis(domain=False, ticks=False, labelColor="#475569", gridColor="#E2E8F0")
    )


def _weekly_chart(weekly: dict[date, int]) -> alt.Chart:
    latest = max(weekly)
    data = alt.Data(values=[
        {"Week": start.isoformat(), "Label": start.strftime("%b %d"), "Applications": count, "Current": start == latest}
        for start, count in weekly.items()
    ])
    return (
        alt.Chart(data)
        .mark_bar(cornerRadiusEnd=4)
        .encode(
            x=alt.X("Label:O", sort=None, title=None, axis=alt.Axis(labelAngle=0, labelPadding=8)),
            y=alt.Y("Applications:Q", title=None, axis=alt.Axis(tickMinStep=1), scale=alt.Scale(domainMin=0, domainMax=max(1, max(weekly.values())))),
            color=alt.condition(alt.datum.Current, alt.value("#4F46E5"), alt.value("#A5B4FC")),
            tooltip=[alt.Tooltip("Week:N", title="Week of"), "Applications:Q"],
        )
        .properties(height=220)
        .configure_view(stroke=None)
        .configure_axis(domain=False, ticks=False, labelColor="#475569", gridColor="#E2E8F0")
    )
