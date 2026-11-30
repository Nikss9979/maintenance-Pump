import sqlite3
import streamlit as st
import pandas as pd

from datetime import date

DB_NAME = "pump_data.db"
SERVICE_INTERVAL = 250
WARNING_WEEKS = 2


def connect():
    return sqlite3.connect(DB_NAME)


def create_database():
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS pumps (
            pump_id INTEGER PRIMARY KEY,
            pump_name TEXT NOT NULL,
            last_service_hours REAL
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pump_id INTEGER,
            reading_date TEXT,
            meter_hours REAL,
            operator TEXT,
            UNIQUE(pump_id, reading_date)
        )
    """)

    conn.commit()

    # Create 10 pumps automatically
    for i in range(1, 11):
        cursor.execute("""
            INSERT OR IGNORE INTO pumps
            (pump_id, pump_name, last_service_hours)
            VALUES (?, ?, NULL)
        """, (i, f"Pump {i:02d}"))

    conn.commit()
    conn.close()


def get_pumps():
    conn = connect()
    data = conn.execute(
        "SELECT * FROM pumps ORDER BY pump_id"
    ).fetchall()
    conn.close()
    return data


def save_reading(pump_id, date, hours, operator):
    conn = connect()
    cursor = conn.cursor()

    cursor.execute("""
        INSERT INTO readings
        (pump_id, reading_date, meter_hours, operator)
        VALUES (?, ?, ?, ?)
    """, (pump_id, date, hours, operator))

    conn.commit()
    conn.close()


def get_readings(pump_id):
    conn = connect()
    data = conn.execute("""
        SELECT reading_date, meter_hours, operator
        FROM readings
        WHERE pump_id = ?
        ORDER BY reading_date DESC, id DESC
    """, (pump_id,)).fetchall()
    conn.close()
    return data


def update_service_hours(pump_id, hours):
    conn = connect()
    conn.execute("""
        UPDATE pumps
        SET last_service_hours = ?
        WHERE pump_id = ?
    """, (hours, pump_id))
    conn.commit()
    conn.close()


create_database()

st.set_page_config(
    page_title="Pump Maintenance Planner",
    page_icon="⚙️",
    layout="wide"
)


def get_forecast(pump):
    pump_id, pump_name, last_service = pump
    readings = get_readings(pump_id)

    if not readings or last_service is None:
        return {
            "pump": pump_name,
            "status": "Needs data",
            "current": None,
            "previous": None,
            "weekly": None,
            "remaining": None,
            "weeks": None
        }

    current_date, current_hours, operator = readings[0]

    if current_hours < last_service:
        status = "Check baseline"
        return {
            "pump": pump_name,
            "status": status,
            "current": current_hours,
            "previous": None,
            "weekly": None,
            "remaining": None,
            "weeks": None
        }

    used = current_hours - last_service
    remaining = SERVICE_INTERVAL - used

    weekly = None
    weeks = None

    if len(readings) >= 2:
        previous_date, previous_hours, _ = readings[1]

        days = (
            date.fromisoformat(current_date)
            - date.fromisoformat(previous_date)
        ).days

        if days > 0 and current_hours >= previous_hours:
            weekly = (
                (current_hours - previous_hours)
                / days * 7
            )

    if remaining <= 0:
        status = "Due now"
    elif weekly is None or weekly <= 0:
        status = "Needs more readings"
    else:
        weeks = remaining / weekly

        if weeks <= WARNING_WEEKS:
            status = "Due soon"
        else:
            status = "Not due"

    return {
        "pump": pump_name,
        "status": status,
        "current": current_hours,
        "previous": (
            readings[1][1] if len(readings) >= 2 else None
        ),
        "weekly": weekly,
        "remaining": max(0, remaining),
        "weeks": weeks
    }


# -------------------------
# SIDEBAR NAVIGATION
# -------------------------

st.sidebar.title("⚙️ Pump Maintenance")

page = st.sidebar.radio(
    "Navigation",
    [
        "Dashboard",
        "Weekly Hour Readings",
        "Pump Details",
        "Service History"
    ]
)

st.sidebar.markdown("---")
st.sidebar.caption("Independent department maintenance system")


# -------------------------
# DASHBOARD
# -------------------------

if page == "Dashboard":

    st.title("Pump Maintenance Dashboard")

    st.write(
        "250-hour service forecasting for all 10 department pumps."
    )

    pumps = get_pumps()
    forecasts = [get_forecast(p) for p in pumps]

    df = pd.DataFrame(forecasts)

    due = (df["status"] == "Due now").sum()
    soon = (df["status"] == "Due soon").sum()
    not_due = (df["status"] == "Not due").sum()
    missing = df["status"].isin(
        ["Needs data", "Needs more readings", "Check baseline"]
    ).sum()

    c1, c2, c3, c4 = st.columns(4)

    c1.metric("Due Now", int(due))
    c2.metric("Due Within 2 Weeks", int(soon))
    c3.metric("Not Due", int(not_due))
    c4.metric("Need Data", int(missing))

    st.markdown("---")

    st.subheader("All Pump Forecasts")

    display = df.rename(columns={
        "pump": "Pump",
        "status": "Service Status",
        "current": "Current Hours",
        "previous": "Previous Hours",
        "weekly": "Weekly Usage",
        "remaining": "Hours Remaining",
        "weeks": "Estimated Weeks"
    })

    st.dataframe(
        display,
        use_container_width=True,
        hide_index=True
    )

    st.subheader("Service Alerts")

    alerts = df[df["status"].isin(["Due now", "Due soon"])]

    if alerts.empty:
        st.success("No pumps currently due or forecast due within 2 weeks.")
    else:
        for _, row in alerts.iterrows():

            if row["status"] == "Due now":
                st.error(
                    f'{row["pump"]}: 250-hour service due.'
                )
            else:
                st.warning(
                    f'{row["pump"]}: Expected service in '
                    f'{row["weeks"]:.1f} weeks.'
                )


# -------------------------
# WEEKLY HOUR READINGS
# -------------------------

elif page == "Weekly Hour Readings":

    st.title("Weekly Pump Hour Readings")

    st.write(
        "Enter only the current meter reading. "
        "The previous reading is retrieved automatically."
    )

    pumps = get_pumps()

    pump_names = {
        p[1]: p[0] for p in pumps
    }

    with st.form("reading_form"):

        pump_name = st.selectbox(
            "Select Pump",
            list(pump_names.keys())
        )

        reading_date = st.date_input(
            "Reading Date",
            value=date.today()
        )

        meter_hours = st.number_input(
            "Current Hour Meter Reading",
            min_value=0.0,
            step=1.0
        )

        operator = st.text_input(
            "Operator / Person Entering Reading"
        )

        submitted = st.form_submit_button(
            "Save Weekly Reading",
            use_container_width=True
        )

    if submitted:

        pump_id = pump_names[pump_name]
        readings = get_readings(pump_id)

        if not operator.strip():
            st.error("Please enter the operator's name.")

        elif readings and meter_hours < readings[0][1]:
            st.error(
                "The new reading cannot be lower than "
                "the previous meter reading. Check the entry."
            )

        elif readings and str(reading_date) <= readings[0][0]:
            st.error(
                "The reading date must be later than "
                "the latest saved reading."
            )

        else:
            try:
                save_reading(
                    pump_id,
                    str(reading_date),
                    meter_hours,
                    operator.strip()
                )

                st.success(
                    f"{pump_name} reading saved successfully!"
                )

                st.rerun()

            except sqlite3.IntegrityError:
                st.error(
                    "A reading already exists for this pump "
                    "on this date."
                )

    st.markdown("---")

    st.subheader("Latest Saved Readings")

    latest = []

    for pump in pumps:
        readings = get_readings(pump[0])

        if readings:
            latest.append({
                "Pump": pump[1],
                "Latest Date": readings[0][0],
                "Current Hours": readings[0][1],
                "Previous Hours": (
                    readings[1][1] if len(readings) > 1 else None
                ),
                "Entered By": readings[0][2]
            })

    if latest:
        st.dataframe(
            pd.DataFrame(latest),
            use_container_width=True,
            hide_index=True
        )
    else:
        st.info("No weekly readings have been entered yet.")


# -------------------------
# PUMP DETAILS
# -------------------------

elif page == "Pump Details":

    st.title("Pump Details")

    pumps = get_pumps()

    pump_names = {
        p[1]: p for p in pumps
    }

    selected = st.selectbox(
        "Select Pump",
        list(pump_names.keys())
    )

    pump = pump_names[selected]
    forecast = get_forecast(pump)

    st.subheader(selected)

    a, b, c = st.columns(3)

    a.metric(
        "Current Hours",
        forecast["current"]
        if forecast["current"] is not None else "N/A"
    )

    b.metric(
        "Hours Remaining",
        forecast["remaining"]
        if forecast["remaining"] is not None else "N/A"
    )

    c.metric(
        "Weekly Usage",
        round(forecast["weekly"], 1)
        if forecast["weekly"] is not None else "N/A"
    )

    if forecast["weeks"] is not None:
        st.metric(
            "Estimated Weeks Until Service",
            round(forecast["weeks"], 1)
        )

    st.markdown("---")

    st.subheader("Update Last Service Reading")

    st.write(
        "Enter the meter reading recorded when the "
        "last 250-hour service was completed."
    )

    baseline = st.number_input(
        "Last Service Meter Reading",
        min_value=0.0,
        value=float(pump[2] or 0),
        step=1.0
    )

    if st.button("Save Service Baseline"):

        if forecast["current"] is not None and baseline > forecast["current"]:
            st.error(
                "Service baseline cannot exceed the current meter reading."
            )
        else:
            update_service_hours(pump[0], baseline)
            st.success("Service baseline updated.")
            st.rerun()

    st.markdown("---")

    st.subheader("Meter Reading History")

    readings = get_readings(pump[0])

    if readings:
        history = pd.DataFrame(
            readings,
            columns=[
                "Date",
                "Hour Meter",
                "Entered By"
            ]
        )

        st.dataframe(
            history,
            use_container_width=True,
            hide_index=True
        )

        chart_data = history.sort_values("Date")

        st.line_chart(
            chart_data.set_index("Date")["Hour Meter"]
        )

    else:
        st.info("No readings recorded for this pump.")


# -------------------------
# SERVICE HISTORY
# -------------------------

elif page == "Service History":

    st.title("Service History")

    pumps = get_pumps()

    selected = st.selectbox(
        "Select Pump",
        [p[1] for p in pumps]
    )

    pump = next(p for p in pumps if p[1] == selected)

    readings = get_readings(pump[0])

    st.subheader("Weekly Reading Audit Trail")

    if readings:
        history = pd.DataFrame(
            readings,
            columns=["Date", "Meter Hours", "Entered By"]
        )

        st.dataframe(
            history,
            use_container_width=True,
            hide_index=True
        )

        csv = history.to_csv(index=False).encode("utf-8")

        st.download_button(
            "Download Reading History CSV",
            csv,
            file_name=f"{selected}_history.csv",
            mime="text/csv"
        )

    else:
        st.info("No history available.")