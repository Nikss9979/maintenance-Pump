import streamlit as st
from streamlit_gsheets import GSheetsConnection
import pandas as pd
from datetime import date

# =====================================
# CONFIGURATION
# =====================================

SERVICE_INTERVAL = 250
WARNING_WEEKS = 2

PUMPS_SHEET = "pumps"
READINGS_SHEET = "readings"

PUMPS_COLS = ["pump_id", "pump_name", "last_service_hours"]
READINGS_COLS = ["pump_id", "reading_date", "meter_hours", "operator"]

PUMP_NAMES = [
    "PU001",
    "PU002",
    "PU004",
    "PU005",
    "PU006",
    "PU008",
    "PUS4214",
    "PUS4215",
    "PUS4219",
    "PU043",
    "PU42",
]

# =====================================
# GOOGLE SHEETS DATABASE
# =====================================

conn = st.connection("gsheets", type=GSheetsConnection)


def _read_sheet(sheet_name, columns):
    df = conn.read(worksheet=sheet_name, ttl=0)
    if df is None or df.empty:
        return pd.DataFrame(columns=columns)
    df = df.dropna(how="all")
    for col in columns:
        if col not in df.columns:
            df[col] = None
    return df[columns]


def _write_sheet(sheet_name, df):
    conn.update(worksheet=sheet_name, data=df)
    st.cache_data.clear()


def initialize_database():
    pumps_df = _read_sheet(PUMPS_SHEET, PUMPS_COLS)

    existing_ids = set()
    if not pumps_df.empty:
        pumps_df["pump_id"] = pd.to_numeric(pumps_df["pump_id"], errors="coerce")
        pumps_df = pumps_df.dropna(subset=["pump_id"])
        pumps_df["pump_id"] = pumps_df["pump_id"].astype(int)
        existing_ids = set(pumps_df["pump_id"].tolist())

    updated = False
    new_rows = []
    for i, pump_name in enumerate(PUMP_NAMES, start=1):
        if i in existing_ids:
            mask = pumps_df["pump_id"] == i
            if pumps_df.loc[mask, "pump_name"].iloc[0] != pump_name:
                pumps_df.loc[mask, "pump_name"] = pump_name
                updated = True
        else:
            new_rows.append({
                "pump_id": i,
                "pump_name": pump_name,
                "last_service_hours": None,
            })
            updated = True

    if new_rows:
        pumps_df = pd.concat([pumps_df, pd.DataFrame(new_rows)], ignore_index=True)

    if updated:
        pumps_df = pumps_df.sort_values("pump_id").reset_index(drop=True)
        _write_sheet(PUMPS_SHEET, pumps_df)


def get_pumps():
    df = _read_sheet(PUMPS_SHEET, PUMPS_COLS)
    if df.empty:
        return []
    df["pump_id"] = pd.to_numeric(df["pump_id"], errors="coerce").astype(int)
    df["last_service_hours"] = pd.to_numeric(df["last_service_hours"], errors="coerce")
    df = df.sort_values("pump_id")

    pumps = []
    for _, row in df.iterrows():
        last_srv = None if pd.isna(row["last_service_hours"]) else float(row["last_service_hours"])
        pumps.append((int(row["pump_id"]), str(row["pump_name"]), last_srv))
    return pumps


def get_readings(pump_id):
    df = _read_sheet(READINGS_SHEET, READINGS_COLS)
    if df.empty:
        return []
    df["pump_id"] = pd.to_numeric(df["pump_id"], errors="coerce")
    df["meter_hours"] = pd.to_numeric(df["meter_hours"], errors="coerce")
    df["reading_date"] = df["reading_date"].astype(str)
    df = df[df["pump_id"] == pump_id].copy()
    if df.empty:
        return []

    df = df.sort_values(by=["reading_date"], ascending=False)
    return [
        (str(row["reading_date"]), float(row["meter_hours"]), str(row["operator"]))
        for _, row in df.iterrows()
    ]


def save_reading(pump_id, reading_date, hours, operator):
    df = _read_sheet(READINGS_SHEET, READINGS_COLS)
    if not df.empty:
        dup = df[
            (pd.to_numeric(df["pump_id"], errors="coerce") == pump_id)
            & (df["reading_date"].astype(str) == str(reading_date))
        ]
        if not dup.empty:
            raise ValueError("Duplicate date")

    new_row = pd.DataFrame([{
        "pump_id": int(pump_id),
        "reading_date": str(reading_date),
        "meter_hours": float(hours),
        "operator": str(operator),
    }])
    df = pd.concat([df, new_row], ignore_index=True)
    _write_sheet(READINGS_SHEET, df)


def update_service_hours(pump_id, hours):
    df = _read_sheet(PUMPS_SHEET, PUMPS_COLS)
    df["pump_id"] = pd.to_numeric(df["pump_id"], errors="coerce").astype(int)
    df.loc[df["pump_id"] == pump_id, "last_service_hours"] = float(hours)
    _write_sheet(PUMPS_SHEET, df)


# =====================================
# SERVICE FORECAST
# =====================================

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
            "weeks": None,
        }

    current_date, current_hours, operator = readings[0]

    if current_hours < last_service:
        return {
            "pump": pump_name,
            "status": "Check baseline",
            "current": current_hours,
            "previous": None,
            "weekly": None,
            "remaining": None,
            "weeks": None,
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
            weekly = (current_hours - previous_hours) / days * 7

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
        "previous": readings[1][1] if len(readings) >= 2 else None,
        "weekly": weekly,
        "remaining": max(0, remaining),
        "weeks": weeks,
    }


# =====================================
# STREAMLIT SETTINGS
# =====================================

st.set_page_config(
    page_title="Pump Maintenance Planner",
    page_icon="⚙️",
    layout="wide",
)

if "db_initialized" not in st.session_state:
    initialize_database()
    st.session_state["db_initialized"] = True


# =====================================
# SIDEBAR
# =====================================

st.sidebar.title("⚙️ Pump Maintenance")

page = st.sidebar.radio(
    "Navigation",
    [
        "Dashboard",
        "Weekly Hour Readings",
        "Pump Details",
        "Service History",
    ],
)

st.sidebar.markdown("---")

st.sidebar.info(
    "Pump Maintenance System\n\n"
    "Service Interval: 250 Hours\n\n"
    "Advance Warning: 2 Weeks\n\n"
    "Total Pumps: 11"
)


# =====================================
# DASHBOARD
# =====================================

if page == "Dashboard":
    st.title("⚙️ Pump Maintenance Dashboard")
    st.write("250-hour service forecasting for all 11 pumps.")
