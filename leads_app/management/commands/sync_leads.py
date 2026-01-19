import os
import datetime as dt
from django.core.management.base import BaseCommand
from django.conf import settings
from leads_app.models import Lead, Team
import gspread
from google.oauth2.service_account import Credentials

SHEET_KEY = getattr(settings, "SHEET_KEY", None)

DEFAULT_WORKSHEET = getattr(settings, "SHEET_TAB", "CLIENT DATA")
WORKSHEET = os.getenv("SHEET_TAB_CLIENT", DEFAULT_WORKSHEET)


def _s(v):
    if v is None:
        return ""
    if isinstance(v, (int, float)):
        return str(v)
    return str(v).strip()

def set_char_field(lead, field_name, value):
    """Lead model ke CharField ke liye: strip + max_length tak truncate."""
    s = _s(value)
    try:
        field = Lead._meta.get_field(field_name)
        max_len = getattr(field, "max_length", None)
    except Exception:
        max_len = None

    if max_len:
        s = s[:max_len]

    setattr(lead, field_name, s)

def _parse_date(s):
    s = _s(s)
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except Exception:
            pass
    return None


class Command(BaseCommand):
    help = "Sync Google Sheet (CLIENT DATA) into Lead table"
    

    def handle(self, *args, **kwargs):
        if not SHEET_KEY:
            self.stderr.write("SHEET_KEY not set in settings.")
            return

        json_path = getattr(settings, "SERVICE_JSON", None)
        if not json_path:
            self.stderr.write("SERVICE_JSON path not set in settings.")
            return

        scopes = [
            "https://www.googleapis.com/auth/spreadsheets.readonly",
            "https://www.googleapis.com/auth/drive.readonly",
        ]
        creds = Credentials.from_service_account_file(json_path, scopes=scopes)
        gc = gspread.authorize(creds)

        sh = gc.open_by_key(SHEET_KEY)
        ws = sh.worksheet(WORKSHEET)

        # IMPORTANT: 
        rows = ws.get_all_records()   
        self.stdout.write(f"Fetched {len(rows)} rows from Google Sheet")

        for r in rows:
            enq = _s(r.get("ENQNO"))
            if not enq:
                continue

            team_name = _s(r.get("TEAM"))
            team = None
            if team_name:
                team, _ = Team.objects.get_or_create(name=team_name.strip())
            lead, _ = Lead.objects.get_or_create(enq_no=enq)
            lead.team = team
            set_char_field(lead, "name", r.get("NAME"))
            set_char_field(lead, "address", r.get("ADDRESS"))
            set_char_field(lead, "city", r.get("CITY"))
            set_char_field(lead, "district", r.get("DISTRICT"))
            set_char_field(lead, "state", r.get("STATE"))
            set_char_field(lead, "mobile", r.get("MOBILE"))
            set_char_field(lead, "date_raw", r.get("DATE"))
            lead.disp_date = _parse_date(r.get("DISP. DATE"))
            set_char_field(lead, "month_year", r.get("MONTH YEAR"))
            set_char_field(lead, "total_year", r.get("TOTAL YEAR"))
            set_char_field(lead, "type", r.get("TYPE"))
            set_char_field(lead, "capacity", r.get("CAPACITY"))
            set_char_field(lead, "mwp", r.get("MWP"))

            # scope flags 
            set_char_field(lead, "lab", r.get("LAB"))
            set_char_field(lead, "jar", r.get("JAR"))
            set_char_field(lead, "pouch", r.get("POUCH"))
            set_char_field(lead, "blow", r.get("BLOW"))
            set_char_field(lead, "bottle", r.get("BOTTLE"))
            set_char_field(lead, "batch", r.get("BATCH"))
            set_char_field(lead, "labeling", r.get("LABELING"))
            set_char_field(lead, "bulk", r.get("BULK"))
            set_char_field(lead, "glass", r.get("GLASS"))
            set_char_field(lead, "chiller", r.get("CHILLER"))
            set_char_field(lead, "soda", r.get("SODA"))
            set_char_field(lead, "alkaline", r.get("ALKALINE"))
            set_char_field(lead, "vat", r.get("VAT"))
            set_char_field(lead, "complimentary", r.get("COMPLIMENTARY"))
            set_char_field(lead, "added", r.get("ADDED"))
            set_char_field(lead, "flavour", r.get("FLAVOUR"))
            set_char_field(lead, "bottle_die", r.get("BOTTLE DIE"))
            set_char_field(lead, "raw_material", r.get("RAW MATERIAL"))
            set_char_field(lead, "battery_coolant", r.get("BATTERY COOLANT"))
            set_char_field(lead, "ro", r.get("RO"))
            set_char_field(lead, "softener", r.get("SOFTENER"))
            set_char_field(lead, "dm", r.get("DM"))
            set_char_field(lead, "mb", r.get("MB"))
            set_char_field(lead, "stp", r.get("STP"))
            set_char_field(lead, "swimming", r.get("SWIMMING"))
            set_char_field(lead, "filtration", r.get("FILTRATION"))
            set_char_field(lead, "uv", r.get("UV"))
            set_char_field(lead, "irone", r.get("IRONE"))
            set_char_field(lead, "edi", r.get("EDI"))
            set_char_field(lead, "other", r.get("OTHER"))

            lead.save()

        self.stdout.write("Lead sync complete.")
