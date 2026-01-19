from django.conf import settings 
from datetime import datetime, date as _date
from datetime import datetime, date, timedelta, time
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Prefetch
from django.http import JsonResponse, HttpResponseForbidden, HttpResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from .forms import ServiceRequestForm
from django.contrib.auth.models import User
from django.utils.dateparse import parse_date
import json
import os
import gspread
from google.oauth2.service_account import Credentials
from collections import Counter
from django.core.paginator import Paginator
from django.template.loader import get_template, render_to_string
from xhtml2pdf import pisa
import csv
from django.contrib import messages
from django.utils import timezone
from django.urls import reverse
import re
from django.db.models import Max, Q, F, Value
from django.core.management import call_command
from types import SimpleNamespace
from django.db import connection, connections
from django.db.models.functions import Lower, Replace


from .models import Lead, ServiceRequest, Team, UserProfile, ServiceCategory, Interaction, SpareQtnRequest, FollowupEntry

def auto_sync_leads():
    return
    """Google Sheet → Lead DB auto-sync for CRM dashboard."""
    try:
        call_command("sync_leads")
    except Exception as e:
        print("Auto sync_leads failed:", e)


def _apply_common_filters(qs, request):
    state = request.GET.get("state", "").strip()
    if state:
        qs = qs.filter(state__iexact=state)

    # from/to
    df = request.GET.get("from", "").strip()
    dt = request.GET.get("to", "").strip()
    def _parse(d):
        try:
            return datetime.strptime(d, "%Y-%m-%d").date()
        except Exception:
            return None
    d_from, d_to = _parse(df), _parse(dt)
    if d_from:
        qs = qs.filter(disp_date__date__gte=d_from if hasattr(Lead, "disp_date") else d_from)
    if d_to:
        qs = qs.filter(disp_date__date__lte=d_to if hasattr(Lead, "disp_date") else d_to)

    # search by ENQNO or mobile
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(enq_no__icontains=q) | Q(mobile__icontains=q))

    return qs

def _parse_date(s):
    
    if not s:
        return None

    if isinstance(s, _date):
        return s
    if isinstance(s, datetime):
        return s.date()

    s = str(s).strip()
    if not s:
        return None

    # Try Django ISO parser first (YYYY-MM-DD)
    d = parse_date(s)
    if d:
        return d

    # Try common Indian formats
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d-%m-%y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass

    return None

def _parse_date(val):
    if not val:
        return None
    if isinstance(val, _date):
        return val
    if isinstance(val, datetime):
        return val.date()

    s = str(val).strip()
    if not s:
        return None

    d = parse_date(s)  
    if d:
        return d

    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d-%m-%y", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(s, fmt).date()
        except Exception:
            pass
    return None

def _pick_base_date(l):
    d = getattr(l, "disp_date", None)
    if d:
        return d if isinstance(d, date) else d.date()
    c = getattr(l, "created_at", None)
    if c:
        return c.date()
    return date.today()

def _age_bucket(base_date: date) -> str:
    years = (timezone.localdate() - base_date).days / 365.25
    if years < 1:   return "UNDER1"
    if years <= 3:  return "BETWEEN1_3"
    return "OVER3"

def _context_for_template(qs, request):
    """Builds the context keys charts/table expect on crm_dashboard.html."""
    qs = _apply_common_filters(qs, request).distinct()

    # chart 1: team-wise bars
    team_counts = (qs.values("team__name")
                     .annotate(cnt=Count("id"))
                     .order_by("team__name"))
    team_labels = [x["team__name"] or "" for x in team_counts]
    team_values = [x["cnt"] for x in team_counts]

    # chart 2: age donut
    buckets = {"UNDER1": 0, "BETWEEN1_3": 0, "OVER3": 0}
    for l in qs.only("disp_date", "date"):
        base = l.disp_date.date() if getattr(l, "disp_date", None) else (
               l.date if getattr(l, "date", None) else timezone.localdate())
        buckets[_age_bucket(base)] += 1

    return {
        "leads": qs,                               
        "team_labels": team_labels,
        "team_values": team_values,
        "age_under1": buckets["UNDER1"],
        "age_between": buckets["BETWEEN1_3"],
        "age_over3": buckets["OVER3"],
    }

def login_view(request):
    if request.method == "POST":
        u = request.POST.get("username")
        p = request.POST.get("password")
        user = authenticate(request, username=u, password=p)

        if user:
            login(request, user)
            prof = UserProfile.objects.filter(user=user).first()

            if prof:
                if prof.role == "SERVICE_MANAGER":
                    return redirect("sm_dashboard")
                if prof.role == "QUOTATION":
                    return redirect("qreq_dashboard")
                if prof.role == "ADMIN_TEAM":
                    return redirect("adminteam_dashboard")
                if prof.role == "CEM":
                    return redirect("cem_dashboard")   

            return redirect("crm_dashboard")

    return render(request, "leads_app/login.html")

def logout_view(request):
    logout(request)
    return redirect("login")

def _to_int(val, default=0):
    try:
        return int(val)
    except (TypeError, ValueError):
        return default

def _get_spare_qtn_manager(category_code: str):
    """
    Find a SERVICE_MANAGER whose sm_categories includes the given category.
    Expect ServiceCategory.code to be 'RO', 'PACKAGING', 'LAB' etc.
    If not found, returns None (request will still be created without manager).
    """
    cat = ServiceCategory.objects.filter(code__iexact=category_code).first()
    if not cat:
        return None

    up = (
        UserProfile.objects
        .select_related("user")
        .filter(role="SERVICE_MANAGER", sm_categories=cat)
        .first()
    )
    return up.user if up else None

def get_daily_followup_from_sheet(user=None, from_date=None, to_date=None):


    try:
        creds = Credentials.from_service_account_file(
            settings.SERVICE_JSON,
            scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"],
        )
        client = gspread.authorize(creds)

        sh = client.open_by_key(settings.SHEET_KEY)
        ws = sh.worksheet(settings.SHEET_TAB_DAILY_FOLLOWUP)

        records = ws.get_all_records()
        print("DF DEBUG: total rows from sheet =", len(records))

        if not records:
            return {
                "rows": [],
                "status_labels": [],
                "status_values": [],
                "type_labels": [],
                "type_values": [],
                "stage_labels": [],
                "stage_values": [],
            }

        sample = records[0]

        def _norm_key(k: str) -> str:
            return str(k).strip().replace(" ", "").replace("_", "").lower()

        by_key = None
        fdate_key = None
        status_key = None
        type_key = None
        stage_key = None

        for k in sample.keys():
            nk = _norm_key(k)
            if not by_key and nk in ("bywhome", "bywhom", "bywhomname"):
                by_key = k
            elif not fdate_key and nk in ("fdate", "followupdate", "followpdate"):
                fdate_key = k
            elif not status_key and nk in ("followpstatus", "followstatus", "status"):
                status_key = k
            elif not type_key and nk in ("followtype", "type"):
                type_key = k
            elif not stage_key and nk in ("followpstage", "followstage", "stage"):
                stage_key = k

        print("DF DEBUG: by_key =", by_key, "fdate_key =", fdate_key)

        # ---------- possible user names build ----------
        import re

        def norm_name(val: str) -> str:
            s = str(val or "").strip().lower()
            # spaces, underscore, dot, hyphen हटा दो
            return re.sub(r"[\s_.-]+", "", s)

        user_keys = set()
        if user is not None:
            candidates = [
                getattr(user, "username", ""),
                getattr(user, "first_name", ""),
                getattr(user, "last_name", ""),
                (getattr(user, "first_name", "") + " " + getattr(user, "last_name", "")).strip(),
            ]
            for c in candidates:
                n = norm_name(c)
                if n:
                    user_keys.add(n)

        print("DF DEBUG: user_keys =", user_keys)

        from datetime import datetime, date as _date

        def _parse_sheet_date(value):
            if not value:
                return None
            if isinstance(value, datetime):
                return value.date()
            if isinstance(value, _date):
                return value
            s = str(value).strip()
            if not s:
                return None
            for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%m/%d/%Y"):
                try:
                    return datetime.strptime(s, fmt).date()
                except Exception:
                    continue
            return None

        # ---------- पहले check करो: क्या sheet में user नाम से एक भी row है? ----------
        has_user_rows = False
        if user_keys and by_key:
            for r in records:
                sheet_name_norm = norm_name(r.get(by_key, ""))
                if sheet_name_norm in user_keys:
                    has_user_rows = True
                    break
        print("DF DEBUG: has_user_rows =", has_user_rows)

        filtered = []
        for r in records:
            if has_user_rows and user_keys and by_key:
                sheet_name_norm = norm_name(r.get(by_key, ""))
                if sheet_name_norm not in user_keys:
                    continue

            # date-wise filter
            if (from_date or to_date) and fdate_key:
                row_date = _parse_sheet_date(r.get(fdate_key, ""))
                if row_date is None:
                    continue
                if from_date and row_date < from_date:
                    continue
                if to_date and row_date > to_date:
                    continue

            filtered.append(r)

        print("DF DEBUG: filtered rows (final) =", len(filtered))

        if not filtered:
            return {
                "rows": [],
                "status_labels": [],
                "status_values": [],
                "type_labels": [],
                "type_values": [],
                "stage_labels": [],
                "stage_values": [],
            }

        # -------- charts के counter सिर्फ filtered rows पर --------
        c_status = Counter()   # Plant Status
        c_type = Counter()     # Follow Type (reference)
        c_stage = Counter()    # Client Type

        for r in filtered:
            # Plant Status (column may be "Plant_Status" or "Plant Status")
            plant_status = str(
                r.get("Plant_Status")
                or r.get("Plant Status")
                or "NA"
            )
            c_status[plant_status] += 1

            # Follow Type (existing column)
            follow_type = str(r.get("FollowType") or "NA")
            c_type[follow_type] += 1

            # Client Type (column may be "Client_Type" or "Client Type")
            client_type = str(
                r.get("Client_Type")
                or r.get("Client Type")
                or "NA"
            )
            c_stage[client_type] += 1

        return {
            "rows": filtered,
            "total": len(filtered),
            "status_labels": list(c_status.keys()),
            "status_values": list(c_status.values()),
            "type_labels": list(c_type.keys()),
            "type_values": list(c_type.values()),
            "stage_labels": list(c_stage.keys()),
            "stage_values": list(c_stage.values()),
        }

    except Exception as e:
        print("DAILY FOLLOWUP sheet error:", e)
        return {
            "rows": [],
            "status_labels": [],
            "status_values": [],
            "type_labels": [],
            "type_values": [],
            "stage_labels": [],
            "stage_values": [],
        }

@login_required
def crm_dashboard(request):

    # auto_sync_leads()
    
    prof = UserProfile.objects.filter(user=request.user).first()
    qs = Lead.objects.all().select_related("team").prefetch_related("interactions")

    if prof and prof.role in ("CRM_EXEC", "SERVICE_MANAGER"):
        team_ids = list(prof.teams.values_list("id", flat=True))
        qs = qs.filter(team_id__in=team_ids) if team_ids else Lead.objects.none()

    # ----- filters from top strip -----
    q = (request.GET.get("q") or "").strip()
    state_like = (request.GET.get("state") or "").strip()
    d_from = _parse_date(request.GET.get("from", "") or "")
    d_to = _parse_date(request.GET.get("to", "") or "")
    sel_team = (request.GET.get("team") or "").strip()
    sel_ages = request.GET.getlist("age")
    sel_enq_for = (request.GET.get("enq_for") or "").strip()

    if q:
        qs = qs.filter(
            Q(enq_no__icontains=q)
            | Q(mobile__icontains=q)
            | Q(name__icontains=q)
        )
    if state_like:
        qs = qs.filter(state__icontains=state_like)
    if sel_team:
        qs = qs.filter(team__name=sel_team)
    if d_from:
        qs = qs.filter(
            Q(disp_date__gte=d_from)
            | (Q(disp_date__isnull=True) & Q(created_at__date__gte=d_from))
        )
    if d_to:
        qs = qs.filter(
            Q(disp_date__lte=d_to)
            | (Q(disp_date__isnull=True) & Q(created_at__date__lte=d_to))
        )

    # ENQUIRY CATEGORY FILTER (DB Leads)
    if sel_enq_for:
        if sel_enq_for == "RO / WTP":
            qs = qs.filter(
                Q(ro=1) | Q(softener=1) | Q(filtration=1) | Q(dm=1) | Q(stp=1) | Q(uv=1)
            )
        elif sel_enq_for == "PACKAGING":
            qs = qs.filter(
                Q(bottle=1) | Q(labeling=1) | Q(blow=1) | Q(jar=1) | Q(mb=1)
            )
        elif sel_enq_for == "LAB":
            qs = qs.filter(lab=1)
        else:
            qs = qs.exclude(
                Q(ro=1) | Q(softener=1) | Q(filtration=1) | Q(dm=1) | 
                Q(stp=1) | Q(uv=1) |
                Q(bottle=1) | Q(labeling=1) | Q(blow=1) |
                Q(jar=1) | Q(mb=1) | Q(lab=1)
            )

    all_leads = list(qs.order_by("-created_at")[:2000])

    # age filter
    if sel_ages:
        leads = [l for l in all_leads if _age_bucket(_pick_base_date(l)) in sel_ages]
    else:
        leads = all_leads

    # ----- team-wise counts (bar chart) -----
    team_counts = {}
    for l in leads:
        key = l.team.name if l.team else "UNASSIGNED"
        team_counts[key] = team_counts.get(key, 0) + 1

    # ----- age buckets (donut chart) -----
    age_bins = {"UNDER1": 0, "BETWEEN1_3": 0, "OVER3": 0}
    for l in leads:
        age_bins[_age_bucket(_pick_base_date(l))] += 1

    # ----- Spare Qtn Req rows (OLD QTN_STATUS_OLD) - userwise latest -----
    def _norm_user(s: str) -> str:
        return (str(s or "").strip().lower().replace(" ", "").replace("_", ""))

    logged_user_norm = _norm_user(request.user.username) or _norm_user(request.user.first_name)

    qtn_rows = []

    sp_qs = (
        SpareQtnRequest.objects
        .select_related("lead", "manager", "created_by")
        .filter(created_by=request.user)
        .order_by("-updated_at", "-id")
    )
    # date filter same as top strip
    df = request.GET.get("from", "").strip()
    dt = request.GET.get("to", "").strip()
    d_from = _parse_date(df) if df else None
    d_to   = _parse_date(dt) if dt else None

    if d_from:
        sp_qs = sp_qs.filter(created_at__date__gte=d_from)
    if d_to:
        sp_qs = sp_qs.filter(created_at__date__lte=d_to)

    for sp in sp_qs[:300]:
        lead = sp.lead
        qtn_rows.append({
            "lead": lead,
            "first_qtn": SimpleNamespace(remarks=sp.last_remark or "-"),
            "current_status": sp.status or "",
            "qtn_remark": sp.last_remark or "",
            "updated_by": sp.manager or sp.created_by,
        })

    # ----- Spare Qtn Req rows (PORTFOLIO: no legacy dbo tables) -----
    qtn_rows = []

    df = request.GET.get("from", "").strip()
    dt = request.GET.get("to", "").strip()
    d_from_qtn = _parse_date(df) if df else None
    d_to_qtn   = _parse_date(dt) if dt else None

    sp_qs = (
        SpareQtnRequest.objects
        .select_related("lead", "manager", "created_by")
        .filter(created_by=request.user)
        .order_by("-updated_at", "-id")
    )

    if d_from_qtn:
        sp_qs = sp_qs.filter(created_at__date__gte=d_from_qtn)
    if d_to_qtn:
        sp_qs = sp_qs.filter(created_at__date__lte=d_to_qtn)

    for sp in sp_qs[:300]:
        qtn_rows.append({
            "lead": sp.lead,
            "first_qtn": SimpleNamespace(remarks=sp.last_remark or "-"),
            "current_status": sp.status or "",
            "qtn_remark": sp.last_remark or "",
            "updated_by": sp.manager or sp.created_by,
        })

    # ===== Rejected Spare QTN  =====
    rejected_qtn_rows = (
        SpareQtnRequest.objects
        .select_related("lead", "manager")
        .filter(created_by=request.user, status="REJECTED")
        .order_by("-updated_at")
    )

    # ----- pagination for leads table (with "All") -----
    total_leads = len(leads)
    per_page_raw = request.GET.get("per_page", "20")
    show_all = per_page_raw == "all"

    if total_leads == 0:
        page = 1
        per_page = 0
        start = 0
        end = 0
        page_leads = []
        total_pages = 1
    elif show_all:
        per_page = total_leads
        page = 1
        start = 0
        end = total_leads
        page_leads = leads
        total_pages = 1
    else:
        try:
            per_page = int(per_page_raw)
        except ValueError:
            per_page = 20
        if per_page <= 0:
            per_page = 20
        if per_page > 500:
            per_page = 500

        try:
            page = int(request.GET.get("page", "1"))
        except ValueError:
            page = 1
        if page < 1:
            page = 1

        start = (page - 1) * per_page
        end = start + per_page
        if start >= total_leads:
            page = 1
            start = 0
            end = per_page
        page_leads = leads[start:end]
        total_pages = (total_leads + per_page - 1) // per_page

    # ========= ESCALATE ACTIONS SUMMARY (per lead) =========
    lead_ids = [l.id for l in page_leads]

    # 1) Latest Data Update (Interaction)
    update_map = {}
    for row in (
        Interaction.objects
        .filter(lead_id__in=lead_ids)
        .order_by()  
        .values("lead_id")
        .annotate(last_ts=Max("timestamp"))
    ):
        ts = row["last_ts"]
        if ts:
            update_map[row["lead_id"]] = ts.date()

    # 2) Latest Service Request (use DEADLINE as service date; status kuch bhi ho)
    sr_map = {}
    for row in (
        ServiceRequest.objects
        .filter(lead_id__in=lead_ids)
        .order_by()
        .values("lead_id")
        .annotate(last_dt=Max("created_at"))
    ):

        dt = row["last_dt"]
        if dt:
            sr_map[row["lead_id"]] = dt     

    # 3) Latest Spare Qtn Request
    sp_map = {}
    for row in (
        SpareQtnRequest.objects
        .filter(lead_id__in=lead_ids)
        .order_by()  # IMPORTANT
        .values("lead_id")
        .annotate(last_dt=Max("created_at"))
    ):
        dt = row["last_dt"]
        if dt:
            sp_map[row["lead_id"]] = dt.date()

    # Har lead ke liye final text ready karo
    for l in page_leads:
        parts = []

        dt = update_map.get(l.id)
        if dt:
            parts.append(f"Data update {dt.strftime('%d/%m/%Y')}")

        dt = sr_map.get(l.id)
        if dt:
            parts.append(f"Service request {dt.strftime('%d/%m/%Y')}")

        dt = sp_map.get(l.id)
        if dt:
            parts.append(f"Spare qtn {dt.strftime('%d/%m/%Y')}")

        l.escalation_status = " | ".join(parts)

    start_index = start + 1 if total_leads else 0
    end_index = min(end, total_leads)

    # ----- CRM SR list -----
    crm_srs_qs = (
        ServiceRequest.objects
        .select_related("lead", "assigned_to", "created_by")
    )

    if request.user.is_superuser:
        pass  
    else:
        crm_srs_qs = crm_srs_qs.filter(crm_name__iexact=request.user.username)


    if q:
        crm_srs_qs = crm_srs_qs.filter(
            Q(lead__enq_no__icontains=q)
            | Q(lead__mobile__icontains=q)
            | Q(lead__name__icontains=q)
        )
    if state_like:
        crm_srs_qs = crm_srs_qs.filter(lead__state__icontains=state_like)


    crm_srs = []
    for sr in crm_srs_qs:
        base = _pick_base_date(sr.lead)
        if d_from and base < d_from:
            continue
        if d_to and base > d_to:
            continue

        code = _age_bucket(base)
        if sel_ages and code not in sel_ages:
            continue

        sr.age_code = code
        crm_srs.append(sr)

    # ===== CRM SUMMARY + CHART DATA =====

    # 1) My Assigned Leads summary
    leads_open = sum(
        1 for l in leads
        if (l.status or "").upper() not in ["ORDER_BOOK", "DONE", "CLOSED"]
    )
    leads_order = sum(
        1 for l in leads
        if (l.status or "").upper() == "ORDER_BOOK"
    )

    # 2) Service Request summary + STATUS chart
    sr_total = len(crm_srs)
    sr_status_counter = Counter()
    for s in crm_srs:
        st = (getattr(s, "status", "") or "UNKNOWN").upper()
        sr_status_counter[st] += 1

    crm_sr_status_labels = list(sr_status_counter.keys())
    crm_sr_status_values = [sr_status_counter[k] for k in crm_sr_status_labels]

    # 3) Service Request CATEGORY chart
    sr_cat_counter = Counter()
    for s in crm_srs:
        blob = " ".join([
            getattr(s, "category", "") or "",
            getattr(s, "service_for", "") or "",
            getattr(getattr(s, "lead", None), "enq_for", "") or "",
            getattr(getattr(s, "lead", None), "lead_for", "") or "",
        ]).lower()

        if "lab" in blob:
            key = "LAB"
        elif any(k in blob for k in ["pack", "rfc", "bottle", "label", "shrink", "wrapper"]):
            key = "PACKAGING"
        elif any(k in blob for k in [" ro", "ro ", "softener", "wtp", "etp", "stp"]):
            key = "RO / WTP"
        else:
            key = "OTHER"

        sr_cat_counter[key] += 1

    crm_sr_cat_labels = list(sr_cat_counter.keys())
    crm_sr_cat_values = [sr_cat_counter[k] for k in crm_sr_cat_labels]

    # 4) Spare QTN by STATUS
    spare_status_counter = Counter()
    for row in qtn_rows:
        st = (row.get("current_status") or "UNKNOWN").upper()
        spare_status_counter[st] += 1

    crm_spare_status_labels = list(spare_status_counter.keys())
    crm_spare_status_values = [spare_status_counter[k] for k in crm_spare_status_labels]

    # 5) Lead Report summary
    lead_report_rows = []
    lead_report_total = 0

    crm_summary = {
        "leads_total": total_leads,
        "leads_open": leads_open,
        "leads_order": leads_order,
        "sr_total": sr_total,
        "sr_open": sr_status_counter.get("PENDING", 0) +
                   sr_status_counter.get("UNDER PROCESS", 0) +
                   sr_status_counter.get("HOLD", 0),
        "sr_done": sr_status_counter.get("DONE", 0),
        "spare_total": len(qtn_rows),
        "spare_pending": spare_status_counter.get("PENDING", 0),
        "lead_report_total": lead_report_total,
    }

    # ----- dropdown data for New Enq popup -----
    users = User.objects.filter(is_active=True).order_by("first_name", "last_name")
    roles = (
        UserProfile.objects
        .values_list("role", flat=True)
        .exclude(role__isnull=True)
        .exclude(role__exact="")
        .distinct()
        .order_by("role")
    )

    # ========== GOOGLE SHEET (CLIENT DATA) ==========
    client_data_rows = []
    client_status_map = {}          # ENQNO -> CLIENT STATUS

    try:
        sheet_key = settings.SHEET_KEY
        json_path = settings.SERVICE_JSON
        client_tab = os.getenv("SHEET_TAB_CLIENT", "CLIENT DATA")
        if sheet_key and json_path and client_tab:
            scopes = [
                "https://www.googleapis.com/auth/spreadsheets.readonly",
                "https://www.googleapis.com/auth/drive.readonly",
            ]
            creds = Credentials.from_service_account_file(json_path, scopes=scopes)
            client = gspread.authorize(creds)
            sh = client.open_by_key(sheet_key)
            try:
                ws_client = sh.worksheet(client_tab)
            except Exception:
                ws_client = None
                for w in sh.worksheets():
                    if w.title.strip().lower() == client_tab.strip().lower():
                        ws_client = w
                        break
            if ws_client:
                client_data_rows = ws_client.get_all_records()

                # ENQNO → CLIENT STATUS mapping
                for rec in client_data_rows:
                    enq_no = str(
                        rec.get("ENQNO")
                        or rec.get("Enq No")
                        or rec.get("ENQ NO")
                        or rec.get("EnqNo")
                        or ""
                    ).strip()
                    if not enq_no:
                        continue

                    status = (
                        rec.get("CLIENT STATUS")
                        or rec.get("Client Status")
                        or rec.get("Client_Status")
                        or rec.get("Client status")
                        or ""
                    )
                    client_status_map[enq_no] = status

    except Exception as e:
        print("CLIENT DATA sheet error:", e)
        client_status_map = {}

    # ENQ sheet (lead report)
    try:
        sheet_key = settings.SHEET_KEY
        json_path = settings.SERVICE_JSON
        enq_tab = os.getenv("SHEET_TAB_ENQ", "Enq")

        if sheet_key and json_path and enq_tab:
            scopes = [
                "https://www.googleapis.com/auth/spreadsheets.readonly",
                "https://www.googleapis.com/auth/drive.readonly",
            ]
            creds = Credentials.from_service_account_file(json_path, scopes=scopes)
            client = gspread.authorize(creds)
            sh = client.open_by_key(sheet_key)

            try:
                ws_enq = sh.worksheet(enq_tab)
            except Exception:
                ws_enq = None
                for w in sh.worksheets():
                    if w.title.strip().lower() == enq_tab.strip().lower():
                        ws_enq = w
                        break

            if ws_enq:

                records = ws_enq.get_all_records()
                # print("ENQ DEBUG: total rows =", len(records))

                # ----- user-wise keys (Enq Received by) -----
                user_keys = set()
                if request.user.username:
                    user_keys.add(request.user.username.strip().lower())
                if request.user.first_name:
                    user_keys.add(request.user.first_name.strip().lower())
                if request.user.last_name:
                    user_keys.add(request.user.last_name.strip().lower())
                full_name = (f"{request.user.first_name} {request.user.last_name}").strip()
                if full_name:
                    user_keys.add(full_name.lower())

                def normalize_enq_name(raw):
                    """'RITIKA (CRM)' -> 'ritika' """
                    if not raw:
                        return ""
                    name_part = str(raw).split("(", 1)[0]
                    return name_part.strip().lower()

                # Timestamp parse helper – From/To filter के लिए
                def parse_ts_to_date(value):
                    if not value:
                        return None
                    if isinstance(value, datetime):
                        return value.date()
                    if isinstance(value, _date):
                        return value
                    s = str(value).strip()
                    if not s:
                        return None
                    for fmt in (
                        "%d/%m/%Y %H:%M:%S",
                        "%d/%m/%Y %H:%M",
                        "%d-%m-%Y %H:%M:%S",
                        "%d-%m-%Y %H:%M",
                        "%Y-%m-%d %H:%M:%S",
                        "%Y-%m-%d %H:%M",
                        "%d/%m/%Y",
                        "%d-%m-%Y",
                        "%Y-%m-%d",
                    ):
                        try:
                            return datetime.strptime(s, fmt).date()
                        except Exception:
                            continue
                    try:
                        return parse_date(s)
                    except Exception:
                        return None

                # पहले check करें sheet में current user के नाम से कोई row है या नहीं
                has_user_rows = False
                if user_keys:
                    for rec in records:
                        sheet_enq_by = rec.get("Enq Received by", "") or ""
                        if normalize_enq_name(sheet_enq_by) in user_keys:
                            has_user_rows = True
                            break
                # print("ENQ DEBUG: has_user_rows =", has_user_rows)

                lead_report_rows = []

                for rec in records:
                    # -------- user filter (Enq Received by) --------
                    sheet_enq_by = rec.get("Enq Received by", "") or ""
                    name_norm = normalize_enq_name(sheet_enq_by)

                    # user-wise filter सिर्फ तब जब has_user_rows True हो
                    if has_user_rows and user_keys and name_norm not in user_keys:
                        continue

                    # -------- STATE filter (top bar) --------
                    if state_like:
                        if state_like.lower() not in str(rec.get("State", "")).lower():
                            continue

                    # -------- ENQUIRY FOR filter (top bar) --------
                    #   RO / WTP, PACKAGING, LAB, OTHER
                    if sel_enq_for:
                        raw_enq_for = str(rec.get("Enq For", "") or "").lower()

                        if "lab" in raw_enq_for:
                            sheet_cat = "LAB"
                        elif any(k in raw_enq_for for k in [
                            "pack", "rfc", "bottle", "label", "shrink", "wrapper"
                        ]):
                            sheet_cat = "PACKAGING"
                        elif any(k in raw_enq_for for k in [
                            " ro", "ro ", "ro/", "ro-", "softener", "wtp",
                            "filtration", "dm", "etp", "stp"
                        ]):
                            sheet_cat = "RO / WTP"
                        else:
                            sheet_cat = "OTHER"

                        # agar top filter se selected category match nahi hui
                        if sheet_cat != sel_enq_for:
                            continue


                    # -------- SEARCH filter q (Formate No / Company / Contact / Remarks / Mobile) --------
                    if q:
                        text_blob = (
                            str(rec.get("Formate Number", "")) + " " +
                            str(rec.get("Company Name", "")) + " " +
                            str(rec.get("Station", "")) + " " +
                            str(rec.get("State", "")) + " " +
                            str(rec.get("Contact Person", "")) + " " +
                            str(rec.get("Contact Number", "")) + " " +
                            str(rec.get("Remarks", "")) + " " +
                            str(sheet_enq_by)
                        ).lower()
                        if q.lower() not in text_blob:
                            continue

                    # -------- DATE filter (From/To) – Timestamp से --------
                    ts_raw = (
                        rec.get("Timestamp", "")
                        or rec.get("Time Stamp", "")
                        or rec.get("Time stamp", "")
                        or rec.get("Last Mkt Foll Date", "")
                    )
                    row_date = parse_ts_to_date(ts_raw)

                    if d_from and row_date and row_date < d_from:
                        continue
                    if d_to and row_date and row_date > d_to:
                        continue

                    # -------- final row append (सारे columns) --------
                    lead_report_rows.append({
                        "timestamp":          ts_raw,
                        "enq_received_by":    sheet_enq_by,
                        "designation":        rec.get("Designation", ""),
                        "company_name":       rec.get("Company Name", ""),
                        "address":            rec.get("Address", ""),
                        "station":            rec.get("Station", ""),
                        "state":              rec.get("State", ""),
                        "contact_person":     rec.get("Contact Person", ""),
                        "contact_number":     rec.get("Contact Number", ""),
                        "email":              rec.get("Email", ""),
                        "enq_for":            rec.get("Enq For", ""),
                        "remarks":            rec.get("Remarks", ""),
                        "format_no":          rec.get("Formate Number", ""),
                        "allot_person":       rec.get("Allot Person", ""),
                        "current_user":       rec.get("Current USER", ""),
                        "current_type":       rec.get("Current Type", ""),
                        "last_mkt_foll_date": rec.get("Last Mkt Foll Date", ""),
                        "last_mkt_remarks":   rec.get("Last Mkt Remarks", ""),
                    })

        lead_report_total = len(lead_report_rows)
        crm_summary["lead_report_total"] = lead_report_total

    except Exception as e:
        print("ENQ sheet error:", e)
        lead_report_rows = []

    for l in page_leads:
        l.sheet_client_status = client_status_map.get(l.enq_no, "")

    # ----- dropdown data for filters (Team + Enq For) -----
    all_teams = Team.objects.all().order_by("name")
    enq_for_options = ["RO / WTP", "PACKAGING", "LAB", "OTHER"]

    return render(request, "leads_app/crm_dashboard.html", {
        "leads": page_leads,
        "q": q,
        "sel_team": sel_team,
        "sel_ages": sel_ages,
        "sel_enq_for": sel_enq_for,
        "filters": {
            "state_like": state_like,
            "date_from": request.GET.get("from", ""),
            "date_to": request.GET.get("to", ""),
        },

        "team_bar_labels": list(team_counts.keys()),
        "team_bar_values": list(team_counts.values()),
        "age_labels": ["OVER3", "BETWEEN1_3", "UNDER1"],
        "age_values": [
            age_bins["OVER3"],
            age_bins["BETWEEN1_3"],
            age_bins["UNDER1"],
        ],

        "crm_srs": crm_srs,
        "total_leads": total_leads,
        "per_page": per_page_raw,
        "page": page,
        "total_pages": total_pages,
        "start_index": start_index,
        "end_index": end_index,

        "qtn_rows": qtn_rows,
        "rejected_qtn_rows": rejected_qtn_rows,
        "users": users,
        "roles": roles,
        "client_data_rows": client_data_rows,
        "lead_report_rows": lead_report_rows,

        "crm_summary": crm_summary,

        "crm_sr_status_labels": json.dumps(crm_sr_status_labels),
        "crm_sr_status_values": json.dumps(crm_sr_status_values),

        "crm_sr_cat_labels": json.dumps(crm_sr_cat_labels),
        "crm_sr_cat_values": json.dumps(crm_sr_cat_values),

        "crm_spare_status_labels": json.dumps(crm_spare_status_labels),
        "crm_spare_status_values": json.dumps(crm_spare_status_values),

        "all_teams": all_teams,
        "enq_for_options": enq_for_options,
    })


@login_required
def sm_dashboard(request):
    user = request.user

    # ---------- BASE SR QUERY ----------
    qs = (
        ServiceRequest.objects
        .select_related("lead", "assigned_to", "created_by")
        .filter(assigned_to=user)
    )

    # ---------- FILTERS FROM UI ----------
    q          = (request.GET.get("q") or "").strip()
    state_like = (request.GET.get("state") or "").strip()
    from_str   = (request.GET.get("from") or "").strip()
    to_str     = (request.GET.get("to") or "").strip()
    sel_ages   = request.GET.getlist("age")
    crm_filter = (request.GET.get("crm") or "").strip()

    # status from chart click 
    raw_status_multi  = request.GET.getlist("status")
    raw_status_single = (request.GET.get("status") or "").strip()
    raw_status_all    = raw_status_multi or ([raw_status_single] if raw_status_single else [])

    # search: ENQNO / mobile
    if q:
        qs = qs.filter(
            Q(lead__enq_no__icontains=q) |
            Q(lead__mobile__icontains=q)
        )

    # state
    if state_like:
        qs = qs.filter(lead__state__iexact=state_like)

    # CRM filter
    if crm_filter:
        qs = qs.filter(created_by__username=crm_filter)

    # status labels → DB codes
    def normalize_status(s: str):
        if not s:
            return None
        s = s.strip().lower()
        if s == "pending":
            return "PENDING"
        if s in ("under process", "under_process", "underprocess"):
            return "UNDER PROCESS"
        if s == "hold":
            return "HOLD"
        if s == "done":
            return "DONE"
        if s in ("cancel", "cancelled", "canceled"):
            return "CANCEL"
        return None

    status_codes = []
    for rs in raw_status_all:
        code = normalize_status(rs)
        if code and code not in status_codes:
            status_codes.append(code)

    if status_codes:
        qs = qs.filter(status__in=status_codes)

    def _parse_date(d):
        try:
            return datetime.strptime(d, "%Y-%m-%d").date()
        except Exception:
            return None

    d_from = _parse_date(from_str)
    d_to   = _parse_date(to_str)

    # base date per lead (disp_date > enq_date > created_at > today)
    def pick_base_date(lead):
        if getattr(lead, "disp_date", None):
            return lead.disp_date
        if getattr(lead, "enq_date", None):
            return lead.enq_date
        if getattr(lead, "created_at", None):
            dt = lead.created_at
            return dt.date() if hasattr(dt, "date") else dt
        return date.today()

    # age bucket helper
    def age_bucket_code(d: date) -> str:
        if not d:
            return "UNDER1"
        days = (date.today() - d).days
        if days < 365:
            return "UNDER1"
        if days <= 3 * 365:
            return "BETWEEN1_3"
        return "OVER3"

    age_code_to_label = {
        "UNDER1":     "Under 1 Year",
        "BETWEEN1_3": "1 to 3 Years",
        "OVER3":      "3+ Years",
    }

    # ---------- FILTER BY DATE ----------
    my_srs = []
    for sr in qs:
        base = pick_base_date(sr.lead)

        if d_from and base < d_from:
            continue
        if d_to and base > d_to:
            continue

        code = age_bucket_code(base)
        if sel_ages and code not in sel_ages:
            continue

        sr.age_code = code
        sr.age_label = age_code_to_label.get(code, code)
        my_srs.append(sr)

    # ---------- AGE BUCKET CHART ----------
    age_bins = {"UNDER1": 0, "BETWEEN1_3": 0, "OVER3": 0}
    for sr in my_srs:
        age_bins[sr.age_code] = age_bins.get(sr.age_code, 0) + 1

    age_labels = ["3+ Years", "1 to 3 Years", "Under 1 Year"]
    age_values = [
        age_bins.get("OVER3", 0),
        age_bins.get("BETWEEN1_3", 0),
        age_bins.get("UNDER1", 0),
    ]

    # ---------- STATUS BAR CHART ----------
    status_counts = {}
    for sr in my_srs:
        code = (getattr(sr, "status", None) or "PENDING").upper()
        status_counts[code] = status_counts.get(code, 0) + 1

    status_order = [
        ("PENDING", "Pending"),
        ("UNDER PROCESS", "Under Process"),
        ("HOLD", "Hold"),
        ("DONE", "Done"),
        ("CANCEL", "Cancel"),
    ]
    bar_labels = [label for code, label in status_order]
    bar_values = [status_counts.get(code, 0) for code, label in status_order]

    # ---------- CRM-WISE BAR CHART ----------
    crm_counts = {}
    for sr in my_srs:
        owner = getattr(sr, "created_by", None)
        key = owner.username if owner else "Unassigned"
        crm_counts[key] = crm_counts.get(key, 0) + 1

    crm_bar_items = sorted(crm_counts.items(), key=lambda x: x[1], reverse=True)
    crm_bar_labels = [lbl for lbl, cnt in crm_bar_items]
    crm_bar_values = [cnt for lbl, cnt in crm_bar_items]

    # ---------- MAIN SR TABLE PAGINATION ----------
    sr_page_num = request.GET.get("sr_page") or 1
    sr_paginator = Paginator(my_srs, 20)           # 20 per page
    sr_page = sr_paginator.get_page(sr_page_num)
    page_srs = sr_page.object_list

    # ---------- SPARE QTN PENDING LIST ----------
    spare_qtns = (
        SpareQtnRequest.objects
        .select_related("lead", "created_by")
        .filter(manager=user, status="PENDING")
        .order_by("-created_at")
    )

    # ---------- SPARE QTN APPROVED ----------
    approved_all = (
        SpareQtnRequest.objects
        .select_related("lead", "created_by")
        .prefetch_related("lead__interactions")
        .filter(manager=user, status="APPROVED")
        .order_by("-updated_at", "-id")
    )

    sm_qtn_rows = []
    for sp in approved_all:
        l = sp.lead
        inters = list(l.interactions.all().order_by("-timestamp"))

        # 1) base [QTN] entry
        base_qtn = None
        for it in reversed(inters):
            txt = (it.remarks or "").strip()
            if txt.startswith("[QTN"):
                base_qtn = it
                break

        current_status = None
        qtn_remark = None
        updated_by = None
        updated_at = None

        # 2) latest STATUS / remark
        for it in inters:
            txt = (it.remarks or "").strip()
            if not txt:
                continue

            if txt.startswith("[QTN_STATUS:"):
                tag, *rest = txt.split("]", 1)
                status_val = tag.replace("[QTN_STATUS:", "").strip()
                if current_status is None:
                    current_status = status_val

                note_text = rest[0].strip() if rest else ""
                if note_text and qtn_remark is None:
                    qtn_remark = note_text
                    updated_by = it.created_by
                    updated_at = it.timestamp

                if current_status and qtn_remark:
                    break
                continue

            if not txt.startswith("[QTN]") and qtn_remark is None:
                qtn_remark = txt
                updated_by = it.created_by
                updated_at = it.timestamp
                if current_status:
                    break

        if current_status is None:
            current_status = (
                getattr(l, "qtn_status", None)
                or sp.status
                or l.status
            )

        if qtn_remark is None:
            qtn_remark = sp.last_remark or current_status

        if updated_by is None:
            last_it = inters[0] if inters else None
            updated_by = (
                last_it.created_by if last_it and last_it.created_by_id
                else sp.manager
            )

        if updated_at is None:
            updated_at = sp.updated_at

        sm_qtn_rows.append({
            "lead": l,
            "first_qtn": base_qtn,
            "current_status": current_status,
            "qtn_remark": qtn_remark,
            "updated_by": updated_by,
            "updated_at": updated_at,
        })

    # ---------- APPROVED LIST PAGINATION ----------
    sm_page_num = request.GET.get("sq_page") or 1
    sm_paginator = Paginator(sm_qtn_rows, 20)   
    sm_page = sm_paginator.get_page(sm_page_num)
    page_rows = sm_page.object_list

    context = {
        "my_srs": page_srs,
        "sr_page": sr_page,

        "q": q,
        "filters": {
            "state_like": state_like,
            "date_from": from_str,
            "date_to": to_str,
        },
        "sel_ages": sel_ages,
        "sel_status": status_codes,
        "sel_crm": crm_filter,
        "age_labels": json.dumps(age_labels),
        "age_values": json.dumps(age_values),
        "bar_labels": json.dumps(bar_labels),
        "bar_values": json.dumps(bar_values),
        "crm_bar_labels": json.dumps(crm_bar_labels),
        "crm_bar_values": json.dumps(crm_bar_values),
        "spare_qtns": spare_qtns,   
        "sm_qtn_rows": page_rows,   
        "sm_qtn_page": sm_page,     
    }
    return render(request, "leads_app/sm_dashboard.html", context)

@login_required
def lead_scope(request, lead_id:int):
    lead = get_object_or_404(Lead, id=lead_id)
    return render(request, "leads_app/_scope_of_supply.html", {"lead": lead})

@login_required
def update_status(request, lead_id: int):
    lead = get_object_or_404(Lead, id=lead_id)

    if request.method != "POST":
        return redirect("crm_dashboard")

    action = (request.POST.get("action") or "").strip()
    source = (request.POST.get("source") or "").strip()

    # ---------- Admin panel---------- 
    if action == "ADMIN_STATUS":
        admin_status = (request.POST.get("admin_status") or "").strip()
        src_mode     = (request.POST.get("source") or "").strip().lower()
        allot_person = (request.POST.get("allot_person") or "").strip()
        format_no    = (request.POST.get("format_no") or "").strip()

        if admin_status:
            parts = [f"[ADMIN_STATUS:{admin_status.upper()}]"]
            extra = []
            if allot_person:
                extra.append(f"Allot Person: {allot_person}")
            if format_no:
                extra.append(f"Format No: {format_no}")
            if extra:
                parts.append(" | ".join(extra))

            Interaction.objects.create(
                lead=lead,
                created_by=request.user,
                remarks=" ".join(parts),
            )

        if src_mode in ("data_update", "new_enq"):
            return redirect(f"/adminteam/dashboard/?mode={src_mode}")
        return redirect("adminteam_dashboard")

    # ---------- 1) NORMAL CRM NOTE  ----------
    if action == "NOTE":
        remarks = (request.POST.get("remarks") or "").strip()
        if remarks:
            Interaction.objects.create(
                lead=lead,
                created_by=request.user,
                remarks=remarks,
            )
        return redirect("crm_dashboard")

    # ---------- 2) Service Manager – ----------
    if action == "assign_sr":
        sr_id = request.POST.get("sr_id")
        if sr_id:
            sr = get_object_or_404(ServiceRequest, id=sr_id)
            sr.assigned_to = request.user
            sr.save(update_fields=["assigned_to"])
        return redirect("sm_dashboard")

    # ---------- 3) QTN Dashboard – status + note / remarks ----------
    qtn_status = (request.POST.get("qtn_status") or "").strip()
    qtn_note   = (request.POST.get("qtn_note") or "").strip()
    remarks    = (request.POST.get("remarks") or "").strip()

    # 3a) QTN Remarks Update – action="QTN_NOTE"
    if action == "QTN_NOTE":
        if remarks:
            Interaction.objects.create(
                lead=lead,
                created_by=request.user,
                remarks=remarks,
            )
        return redirect("qreq_dashboard")

    # 3b) QTN Status Update – source="QTN"
    if source == "QTN" and (qtn_status or qtn_note):
        parts = []
        if qtn_status:
            parts.append(f"[QTN_STATUS:{qtn_status}]")
        if qtn_note:
            parts.append(qtn_note)

        if parts:
            Interaction.objects.create(
                lead=lead,
                created_by=request.user,
                remarks=" ".join(parts),
            )

        if hasattr(lead, "qtn_status") and qtn_status:
            lead.qtn_status = qtn_status
            lead.save(update_fields=["qtn_status"])

        return redirect("qreq_dashboard")

    # ---------- 4) Fallback: normal CRM note ----------
    if remarks:
        Interaction.objects.create(
            lead=lead,
            created_by=request.user,
            remarks=remarks,
        )
    return redirect("crm_dashboard")

@login_required
@require_http_methods(["POST"])
def escalate_lead(request, lead_id: int):
    prof = UserProfile.objects.filter(user=request.user).first()
    if not prof:
        return HttpResponseForbidden("Not allowed")

    lead   = get_object_or_404(Lead, id=lead_id)
    action = (request.POST.get("action") or "").strip().upper()
    note   = (request.POST.get("remarks") or "").strip()

    # ---- Data Update extra fields (if any) ----
    client_status    = (request.POST.get("client_status") or "").strip()
    data_update_note = (request.POST.get("data_update_note") or "").strip()

    # ---- New Enquiry form fields ----
    enq_received_by_id = (request.POST.get("enq_received_by") or "").strip()
    designation        = (request.POST.get("designation") or "").strip()
    company_name       = (request.POST.get("company_name") or "").strip()
    station            = (request.POST.get("station") or "").strip()
    address            = (request.POST.get("address") or "").strip()
    state              = (request.POST.get("state") or "").strip()
    contact_person     = (request.POST.get("contact_person") or "").strip()
    contact_number     = (request.POST.get("contact_number") or "").strip()
    email              = (request.POST.get("email") or "").strip()
    enq_for            = (request.POST.get("enq_for") or "").strip()
    enq_for_other      = (request.POST.get("enq_for_other") or "").strip()
    enq_remarks        = (request.POST.get("enq_remarks") or "").strip()

    received_by_name = ""
    if enq_received_by_id:
        try:
            u = User.objects.get(id=int(enq_received_by_id))
            received_by_name = u.get_full_name() or u.username
        except (User.DoesNotExist, ValueError, TypeError):
            received_by_name = ""

    # ---- Decide new status + tag ----
    if action == "QR":
        new_status = "QTN_REQ"
        tag = "[QTN]"
    elif action == "ADMIN_DATA_UPDATE":
        new_status = "ADMIN_DATA_UPDATE"
        tag = "[DATA_UPDATE]"
    elif action == "ADMIN_NEW_ENQ":
        new_status = "ADMIN_NEW_ENQ"
        tag = "[NEW_ENQ]"
    else:
        new_status = "ESCALATED"
        tag = "[ESCALATE]"

    lead.status = new_status
    lead.save(update_fields=["status"])

    # ---- Build remark text ----
    parts = []

    if action == "ADMIN_DATA_UPDATE":
        if note:
            parts.append(note)
        if client_status:
            parts.append(f"Client Status: {client_status}")
        if data_update_note:
            parts.append(f"Update: {data_update_note}")

    elif action == "ADMIN_NEW_ENQ":
        if received_by_name:
            parts.append(f"Enq Received By: {received_by_name}")
        if designation:
            parts.append(f"Designation: {designation}")
        if company_name:
            parts.append(f"Company: {company_name}")
        if station:
            parts.append(f"Station: {station}")
        if address:
            parts.append(f"Address: {address}")
        if state:
            parts.append(f"State: {state}")
        if contact_person:
            parts.append(f"Contact Person: {contact_person}")
        if contact_number:
            parts.append(f"Contact No: {contact_number}")
        if email:
            parts.append(f"Email: {email}")
        if enq_for:
            final_enq_for = enq_for
            if enq_for.upper() == "OTHER" and enq_for_other:
                final_enq_for = enq_for_other
            parts.append(f"Enq For: {final_enq_for}")
        if enq_remarks:
            parts.append(f"Remarks: {enq_remarks}")

    else:
        if note:
            parts.append(note)

    if not parts:
        parts.append("Escalated to next team")

    text = " | ".join(parts)

    Interaction.objects.create(
        lead=lead,
        created_by=request.user,
        remarks=f"{tag} {text}",
    )

    return redirect("crm_dashboard")

@login_required
def service_request_create(request, lead_id: int):
    lead = get_object_or_404(Lead, id=lead_id)

    if request.method == "POST":
        machine_code = (request.POST.get("machine") or "").strip()     
        call_type    = (request.POST.get("call_type") or "").strip()     
        cust_type    = (request.POST.get("customer_type") or "").strip() 

        client_name  = (request.POST.get("client_name") or lead.name).strip()
        client_mob   = (request.POST.get("client_mobile") or lead.mobile or "").strip()

        issue_text   = (request.POST.get("remarks") or "").strip()

        deadline_str = (request.POST.get("deadline") or "").strip()
        assigned_key = (request.POST.get("assigned_to") or "").strip()  
        zone_name    = (request.POST.get("zone") or "").strip()

        assignee = request.user if assigned_key == "SELF" else User.objects.filter(username=assigned_key).first()

        zone_obj = lead.team
        if not zone_obj and zone_name:
            zone_obj = Team.objects.filter(name__iexact=zone_name).first()

        try:
            dline = datetime.strptime(deadline_str, "%Y-%m-%d").date()
        except Exception:
            dline = timezone.localdate()

        sr = ServiceRequest.objects.create(
            FORMAT_NO=f"ser-{timezone.localdate().year % 100}",
            lead=lead,
            client_name=client_name,
            client_mobile=client_mob,
            zone=zone_obj,                 
            call_type=call_type,           
            customer_type=cust_type,       
            machine=machine_code,         
            machine_details="",
            created_by=request.user,
            assigned_to=assignee,
            issue=issue_text,              
            remarks="",                    
            deadline=dline,
        )

        f = request.FILES.get("file")
        if f:
            sr.crm_file = f
            sr.save(update_fields=["crm_file"])

        return redirect("crm_dashboard")

    sm_users = User.objects.filter(userprofile__role="SERVICE_MANAGER").distinct()
    return render(request, "leads_app/_service_request_form.html", {
        "lead": lead,
        "FORMAT_NO": f"ser-{timezone.localdate().year % 100}",
        "sm_users": sm_users,
    })

@login_required
def qreq_dashboard(request):
    state_like = (request.GET.get("state") or "").strip()
    date_from  = (request.GET.get("from") or "").strip()
    date_to    = (request.GET.get("to") or "").strip()
    q          = (request.GET.get("q") or "").strip()
    request_by_like = (request.GET.get("request_by") or "").strip()

    df = _parse_date(date_from) if date_from else None
    dt = _parse_date(date_to) if date_to else None

    def _norm_user(s: str) -> str:
        return (str(s or "").strip().lower().replace(" ", "").replace("_", ""))

    # ---- SQL: QTN_REQUEST_OLD (NO REMARKS COLUMN) ----
    params = []
    sql = """
    WITH x AS (
        SELECT
            CODE,
            [Timestamp],
            Email_address,
            ENQ_NO,
            PARTY_NAME,
            CITY,
            [STATE],
            QTN_DETAIL,
            REQUEST_BY,
            MOBILE_NUMBER,
            [STATUS],
            ROW_NUMBER() OVER (
                PARTITION BY COALESCE(NULLIF(LTRIM(RTRIM(ENQ_NO)), ''), CODE)
                ORDER BY
                    COALESCE(
                        TRY_CONVERT(datetime, [Timestamp], 103),
                        TRY_CONVERT(datetime, [Timestamp], 120),
                        TRY_CONVERT(datetime, [Timestamp], 101)
                    ) DESC,
                    [Timestamp] DESC
            ) AS rn
        FROM dbo.QTN_REQUEST_OLD
        WHERE 1=1
          AND (ENQ_NO IS NOT NULL OR CODE IS NOT NULL)
    )
    SELECT
        CODE, [Timestamp], Email_address, ENQ_NO, PARTY_NAME, CITY, [STATE],
        QTN_DETAIL, REQUEST_BY, MOBILE_NUMBER, [STATUS]
    FROM x
    WHERE rn = 1
    """

    # filters
    if state_like:
        sql += " AND [STATE] LIKE %s"
        params.append(f"%{state_like}%")

    if request_by_like:
        sql += " AND REQUEST_BY LIKE %s"
        params.append(f"%{request_by_like}%")

    if q:
        sql += " AND (ENQ_NO LIKE %s OR MOBILE_NUMBER LIKE %s OR PARTY_NAME LIKE %s)"
        params.extend([f"%{q}%", f"%{q}%", f"%{q}%"])

    # date filter on Timestamp (supports dd/mm/yyyy or iso)
    if df:
        sql += """
        AND COALESCE(
              TRY_CONVERT(date, [Timestamp], 103),
              TRY_CONVERT(date, [Timestamp], 120),
              TRY_CONVERT(date, [Timestamp], 101)
            ) >= %s
        """
        params.append(df)

    if dt:
        sql += """
        AND COALESCE(
              TRY_CONVERT(date, [Timestamp], 103),
              TRY_CONVERT(date, [Timestamp], 120),
              TRY_CONVERT(date, [Timestamp], 101)
            ) <= %s
        """
        params.append(dt)

    # ---- fetch + map to template structure ----
    rows = []
    with connection.cursor() as cur:
        cur.execute(sql, params)
        data = cur.fetchall()

    for (code, ts, email, enq_no, party, city, state, qtn_detail, request_by, mobile, status) in data:
        key = (str(enq_no or "").strip() or str(code or "").strip())
        if not key:
            continue

        lead = Lead.objects.filter(enq_no__iexact=key).first()
        if not lead:
            # template me update_status + scope open lead.id use hota hai,
            # isliye Lead missing rows ko skip kar rahe hain (crash avoid)
            continue

        # created_by resolve (optional)
        rb_raw = str(request_by or "").strip()
        rb_name = rb_raw.split("(", 1)[0].strip()  # "RAVI (LAB)" -> "RAVI"
        user_obj = User.objects.filter(username__iexact=rb_name).first()

        base_obj = SimpleNamespace(
            timestamp=ts,
            remarks=qtn_detail or "-",
            created_by=user_obj,  # None allowed; template already handles "-"
        )

        rows.append({
            "lead": lead,
            "qtn_base": base_obj,
            "current_status": status or "",
            "last_remark": None,
        })

    ctx = {
        "leads": rows,
        "total_qtn": len(rows),
        "filters": {
            "state_like": state_like,
            "date_from": date_from,
            "date_to": date_to,
            "request_by_like": request_by_like,
        },
        "q": q,
    }
    return render(request, "leads_app/qreq_dashboard.html", ctx)


@login_required
def adminteam_dashboard(request):
    prof = UserProfile.objects.filter(user=request.user).first()
    if not prof or prof.role != "ADMIN_TEAM":
        return HttpResponseForbidden("Not allowed")

    mode = (request.GET.get("mode") or "data_update").lower()
    if mode not in ("data_update", "new_enq"):
        mode = "data_update"

    status_filter = "ADMIN_DATA_UPDATE" if mode == "data_update" else "ADMIN_NEW_ENQ"

    qs = Lead.objects.filter(status=status_filter).prefetch_related(
        Prefetch(
            "interactions",
            queryset=Interaction.objects.select_related("created_by__userprofile").order_by("timestamp"),
        )
    )

    # filters
    q = (request.GET.get("q") or "").strip()
    state_like = (request.GET.get("state") or "").strip()
    d_from = _parse_date(request.GET.get("from", "") or "")
    d_to = _parse_date(request.GET.get("to", "") or "")

    if q:
        qs = qs.filter(
            Q(enq_no__icontains=q)
            | Q(mobile__icontains=q)
            | Q(name__icontains=q)
        )
    if state_like:
        qs = qs.filter(state__icontains=state_like)
    if d_from:
        qs = qs.filter(created_at__date__gte=d_from)
    if d_to:
        qs = qs.filter(created_at__date__lte=d_to)

    leads = list(qs.order_by("-created_at"))

    # =============== NEW ENQUIRY PANEL ===============
    if mode == "new_enq":
        rows = []
        for l in leads:
            inters = list(l.interactions.all())

            # last NEW_ENQ
            last_new = None
            for it in reversed(inters):
                txt = (it.remarks or "").strip()
                if txt.startswith("[NEW_ENQ]"):
                    last_new = it
                    break
            if not last_new and inters:
                last_new = inters[-1]

            # NEW_ENQ details
            data = {
                "enq_received_by": "",
                "designation": "",
                "company": "",
                "station": "",
                "address": "",
                "state": "",
                "contact_person": "",
                "contact_no": "",
                "email": "",
                "enq_for": "",
                "remarks": "",
            }

            if last_new and last_new.remarks:
                text = (last_new.remarks or "").strip()

                if text.startswith("[NEW_ENQ]"):
                    text = text[len("[NEW_ENQ]") :].strip()

                for seg in text.split(" | "):
                    if ":" not in seg:
                        continue
                    label, value = seg.split(":", 1)
                    label = label.strip().lower()
                    value = value.strip()

                    if label == "enq received by":
                        data["enq_received_by"] = value
                    elif label == "designation":
                        data["designation"] = value
                    elif label in ("company", "company name"):
                        data["company"] = value
                    elif label == "station":
                        data["station"] = value
                    elif label == "address":
                        data["address"] = value
                    elif label == "state":
                        data["state"] = value
                    elif label == "contact person":
                        data["contact_person"] = value
                    elif label in ("contact no", "contact number"):
                        data["contact_no"] = value
                    elif label == "email":
                        data["email"] = value
                    elif label == "enq for":
                        data["enq_for"] = value
                    elif label == "remarks":
                        data["remarks"] = value

            # ========== ADMIN FIELDS ONLY ==========
            admin_status = None
            admin_allot_person = None
            admin_format_no = None

            for it in reversed(inters):
                up = getattr(it.created_by, "userprofile", None)
                if not up or up.role != "ADMIN_TEAM":
                    continue

                txt = (it.remarks or "").strip()

                if txt.startswith("[ADMIN_STATUS:"):
                    if admin_status is None:
                        inner = txt[len("[ADMIN_STATUS:") :].split("]", 1)[0]
                        admin_status = inner.strip().upper()

                    if "]" in txt:
                        after = txt.split("]", 1)[1].strip()
                        parts = after.split("|")
                        for part in parts:
                            part = part.strip()
                            lower = part.lower()
                            if lower.startswith("allot person:"):
                                admin_allot_person = part.split(":", 1)[1].strip()
                            elif lower.startswith("format no"):
                                admin_format_no = part.split(":", 1)[1].strip()

            if admin_status is None:
                admin_status = "PENDING"

            rows.append(
                {
                    "lead": l,
                    "data": data,
                    "latest": last_new,
                    "admin_status": admin_status,
                    "admin_allot_person": admin_allot_person or "",
                    "admin_format_no": admin_format_no or "",
                }
            )

        return render(
            request,
            "leads_app/adminteam_dashboard.html",
            {
                "mode": mode,
                "leads": leads,
                "rows": rows,
                "q": q,
                "filters": {
                    "state_like": state_like,
                    "date_from": request.GET.get("from", "") or "",
                    "date_to": request.GET.get("to", "") or "",
                },
            },
        )

    # =============== DATA UPDATE PANEL ===============
    data_rows = []
    for l in leads:
        inters = list(l.interactions.all())

        latest_non_admin = None
        admin_status = None
        admin_allot_person = None
        admin_format_no = None

        for it in reversed(inters):
            up = getattr(it.created_by, "userprofile", None)
            txt = (it.remarks or "").strip()

            if up and up.role == "ADMIN_TEAM":
                if txt.startswith("[ADMIN_STATUS:"):
                    if admin_status is None:
                        inner = txt[len("[ADMIN_STATUS:") :].split("]", 1)[0]
                        admin_status = inner.strip().upper()

                    if "]" in txt:
                        after = txt.split("]", 1)[1].strip()
                        for part in after.split("|"):
                            part = part.strip()
                            lower = part.lower()
                            if lower.startswith("allot person:"):
                                admin_allot_person = part.split(":", 1)[1].strip()
                            elif lower.startswith("format no"):
                                admin_format_no = part.split(":", 1)[1].strip()
            else:
                if latest_non_admin is None:
                    latest_non_admin = it

        if admin_status is None:
            admin_status = "PENDING"

        data_rows.append(
            {
                "lead": l,
                "latest": latest_non_admin,
                "admin_status": admin_status,
                "admin_allot_person": admin_allot_person or "",
                "admin_format_no": admin_format_no or "",
            }
        )

    return render(
        request,
        "leads_app/adminteam_dashboard.html",
        {
            "mode": mode,
            "leads": leads,
            "data_rows": data_rows,
            "q": q,
            "filters": {
                "state_like": state_like,
                "date_from": request.GET.get("from", "") or "",
                "date_to": request.GET.get("to", "") or "",
            },
        },
    )

@login_required
def export_new_enq_excel(request):
    # सिर्फ Admin Team को allow
    prof = UserProfile.objects.filter(user=request.user).first()
    if not prof or prof.role != "ADMIN_TEAM":
        return HttpResponseForbidden("Not allowed")

    # वही base queryset जो adminteam_dashboard में new_enq के लिए है
    qs = Lead.objects.filter(status="ADMIN_NEW_ENQ").prefetch_related(
        Prefetch(
            "interactions",
            queryset=Interaction.objects.select_related("created_by__userprofile").order_by("timestamp"),
        )
    )

    q = (request.GET.get("q") or "").strip()
    state_like = (request.GET.get("state") or "").strip()
    d_from = _parse_date(request.GET.get("from", "") or "")
    d_to   = _parse_date(request.GET.get("to", "") or "")

    if q:
        qs = qs.filter(
            Q(enq_no__icontains=q)
            | Q(mobile__icontains=q)
            | Q(name__icontains=q)
        )
    if state_like:
        qs = qs.filter(state__icontains=state_like)
    if d_from:
        qs = qs.filter(created_at__date__gte=d_from)
    if d_to:
        qs = qs.filter(created_at__date__lte=d_to)

    leads = list(qs.order_by("created_at", "id"))

    export_rows = []

    for l in leads:
        inters = list(l.interactions.all())

        # -------- NEW_ENQ details (same logic जैसा dashboard में है) ----------
        last_new = None
        for it in reversed(inters):
            txt = (it.remarks or "").strip()
            if txt.startswith("[NEW_ENQ]"):
                last_new = it
                break
        if not last_new and inters:
            last_new = inters[-1]

        data = {
            "enq_received_by": "",
            "designation": "",
            "company": "",
            "station": "",
            "address": "",
            "state": "",
            "contact_person": "",
            "contact_no": "",
            "email": "",
            "enq_for": "",
            "remarks": "",
        }

        if last_new and last_new.remarks:
            text = last_new.remarks.strip()
            if text.startswith("[NEW_ENQ]"):
                text = text[len("[NEW_ENQ]") :].strip()

            for seg in text.split(" | "):
                if ":" not in seg:
                    continue
                label, value = seg.split(":", 1)
                label = label.strip().lower()
                value = value.strip()

                if label == "enq received by":
                    data["enq_received_by"] = value
                elif label == "designation":
                    data["designation"] = value
                elif label in ("company", "company name"):
                    data["company"] = value
                elif label == "station":
                    data["station"] = value
                elif label == "address":
                    data["address"] = value
                elif label == "state":
                    data["state"] = value
                elif label == "contact person":
                    data["contact_person"] = value
                elif label in ("contact no", "contact number"):
                    data["contact_no"] = value
                elif label == "email":
                    data["email"] = value
                elif label == "enq for":
                    data["enq_for"] = value
                elif label == "remarks":
                    data["remarks"] = value

        # -------- ADMIN fields: Status + Allot + Format No. ----------
        admin_status = "PENDING"
        allot_person = ""
        format_no = ""

        for it in reversed(inters):
            up = getattr(it.created_by, "userprofile", None) if it.created_by_id else None
            txt = (it.remarks or "").strip()
            if not (up and up.role == "ADMIN_TEAM"):
                continue

            if txt.startswith("[ADMIN_STATUS:"):
                # status
                inner = txt[len("[ADMIN_STATUS:") :].split("]", 1)[0]
                inner = (inner or "").strip().upper()
                if inner:
                    admin_status = inner

                # extra part => Allot Person / Format No.
                if "]" in txt:
                    after = txt.split("]", 1)[1].strip()
                    if after:
                        for part in after.split("|"):
                            part = part.strip()
                            lower = part.lower()
                            if lower.startswith("allot person:"):
                                allot_person = part.split(":", 1)[1].strip()
                            elif lower.startswith("format no"):
                                format_no = part.split(":", 1)[1].strip()
                break

        export_rows.append(
            [
                l.enq_no or "",
                data["enq_received_by"] or "",
                data["designation"] or "",
                data["company"] or "",
                data["station"] or "",
                data["address"] or "",
                data["state"] or l.state or "",
                data["contact_person"] or "",
                data["contact_no"] or l.mobile or "",
                data["email"] or "",
                data["enq_for"] or "",
                allot_person,
                admin_status,
                format_no,
            ]
        )

    # -------- CSV response (Excel में open हो जाएगा) ----------
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="new_enquiry_leads.csv"'

    writer = csv.writer(response)
    writer.writerow(
        [
            "ENQ.NO",
            "Enq Received By",
            "Designation",
            "Company Name",
            "Station",
            "Address",
            "State",
            "Contact Person",
            "Contact No",
            "Email",
            "Enq For",
            "Allot Person",
            "Admin Status",
            "Format No.",
        ]
    )
    for row in export_rows:
        writer.writerow(row)

    return response

@login_required
@require_http_methods(["POST"])
def create_spare_qtn(request, lead_id: int):
    
    lead = get_object_or_404(Lead, id=lead_id)

    category = (request.POST.get("qtn_category") or "").upper().strip()
    remark   = (request.POST.get("remarks") or "").strip()

    if category not in ("RO", "PACKAGING", "LAB"):
        return redirect("crm_dashboard")

    manager = _get_spare_qtn_manager(category)

    sp = SpareQtnRequest.objects.create(
        lead=lead,
        category=category,
        status="PENDING",
        created_by=request.user,   
        manager=manager,           
        last_remark=remark,
    )

    text = f"[SPQTN_REQ:{category}]"
    if remark:
        text += " " + remark

    Interaction.objects.create(
        lead=lead,
        created_by=request.user,
        remarks=text,
    )

    return redirect("crm_dashboard")

@login_required
def followup_entry(request):
    
    if request.method == "POST":
        # new f_* names (form se) + old names as fallback
        date_str = request.POST.get("f_date") or request.POST.get("follow_date")

        total_call = _to_int(
            request.POST.get("f_total_calls") or request.POST.get("total_call")
        )
        call_hr = _to_int(
            request.POST.get("f_hours") or request.POST.get("call_hr")
        )
        call_min = _to_int(
            request.POST.get("f_minutes") or request.POST.get("call_min")
        )
        call_sec = _to_int(
            request.POST.get("f_seconds") or request.POST.get("call_sec")
        )

        # date parse; default = today
        date = _parse_date(date_str) or timezone.localdate()

        # file (optional)
        attachment = request.FILES.get("f_image") or request.FILES.get("attachment")

        defaults = {
            "total_call": total_call,
            "call_hr": call_hr,
            "call_min": call_min,
            "call_sec": call_sec,
        }
        if attachment:
            defaults["attachment"] = attachment

        entry, created = FollowupEntry.objects.update_or_create(
            user=request.user,
            date=date,
            defaults=defaults,
        )

        if created:
            messages.success(request, "Followup saved successfully.")
        else:
            messages.success(request, "Followup updated for this date.")

        return redirect("crm_dashboard")

    return redirect("crm_dashboard")

@login_required
def followup_dashboard(request):
    from_str = request.GET.get("from") or ""
    to_str   = request.GET.get("to") or ""

    d_from = _parse_date(from_str) if from_str else None
    d_to   = _parse_date(to_str) if to_str else None

    # ================= 1) FOLLOWUP ENTRIES (EXISTING) =================
    qs = FollowupEntry.objects.filter(user=request.user)

    if d_from:
        qs = qs.filter(date__gte=d_from)
    if d_to:
        qs = qs.filter(date__lte=d_to)

    qs = qs.order_by("date")

    labels = [e.date.strftime("%d-%b") for e in qs]
    call_values = [e.total_call or 0 for e in qs]

    time_values = [
        (e.call_hr or 0) * 60 + (e.call_min or 0) + (e.call_sec or 0) / 60.0
        for e in qs
    ]

    d_from = _parse_date(from_str) if from_str else None
    d_to   = _parse_date(to_str) if to_str else None

    # if user entered invalid format, ignore filter instead of making everything blank
    if from_str and not d_from:
        print("DEBUG: invalid FROM date:", from_str)
    if to_str and not d_to:
        print("DEBUG: invalid TO date:", to_str)


    # ================= 2) SERVICE REQUEST (MY SR) =================

    # (A) USER KEY NORMALIZE
    u = (request.user.username or "").strip().lower()
    u_norm = u.replace(" ", "").replace("_", "").replace("-", "")

    # (B) Base queryset
    sr_qs = ServiceRequest.objects.select_related("lead", "assigned_to", "created_by", "zone")

    # (C) Robust crm_name normalization in DB (remove space/_/- and lower)
    sr_qs = sr_qs.annotate(
        crm_name_norm=Lower(
            Replace(
                Replace(
                    Replace(F("crm_name"), Value(" "), Value("")),
                    Value("_"), Value("")
                ),
                Value("-"), Value("")
            )
        )
    )

    # (D) Userwise filter
    if not request.user.is_superuser:
        sr_qs = sr_qs.filter(
            Q(crm_name_norm__icontains=u_norm) |   
            Q(assigned_to=request.user) |         
            Q(created_by=request.user)             
        )

    # (E) Date filter ONLY if user selected from/to
    tz = timezone.get_current_timezone()

    if request.GET.get("from") and d_from:
        start_dt = timezone.make_aware(datetime.combine(d_from, time.min), tz)
        sr_qs = sr_qs.filter(created_at__gte=start_dt)

    if request.GET.get("to") and d_to:
        end_dt = timezone.make_aware(datetime.combine(d_to + timedelta(days=1), time.min), tz)
        sr_qs = sr_qs.filter(created_at__lt=end_dt)

    sr_qs = sr_qs.order_by("-id")

    crm_sr_total = sr_qs.count()
    crm_sr_open  = sr_qs.filter(status__in=["PENDING", "UNDER PROCESS", "HOLD"]).count()
    crm_sr_done  = sr_qs.filter(status__in=["DONE", "CLOSED"]).count()

    sr_rows = list(sr_qs[:200])

    # ---- SR Status chart data (FIX: define labels/values) ----
    sr_counts_raw = Counter([(s.status or "UNKNOWN").upper() for s in sr_qs])

    status_order = [
        ("PENDING", "Pending"),
        ("UNDER PROCESS", "Under Process"),
        ("HOLD", "Hold"),
        ("DONE", "Done"),
        ("CLOSED", "Closed"),
        ("CANCEL", "Cancel"),
        ("UNKNOWN", "Unknown"),
    ]

    sr_status_labels = []
    sr_status_values = []
    for code, label in status_order:
        v = sr_counts_raw.get(code, 0)
        if v:
            sr_status_labels.append(label)
            sr_status_values.append(v)

    if not sr_status_labels:
        sr_status_labels = ["No SR"]
        sr_status_values = [0]

    print("DEBUG SR username:", request.user.username, "u_norm:", u_norm, "sr_count:", crm_sr_total)
    print("DEBUG SR sample crm_name:", list(sr_qs.values_list("crm_name", flat=True)[:5]))


   # ================= 3) SPARE QTN REQUEST (MY SPARE) =================

    def _norm_user(s: str) -> str:
        return (str(s or "").strip().lower()
                .replace(" ", "").replace("_", "").replace("-", ""))

    def _parse_any_date(val):
        if not val:
            return None
        if isinstance(val, datetime):
            return val.date()
        if isinstance(val, _date):
            return val
        s = str(val).strip()
        if not s:
            return None
        for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"):
            try:
                return datetime.strptime(s, fmt).date()
            except Exception:
                pass
        try:
            return parse_date(s)
        except Exception:
            return None

    # ---- (A) NEW SpareQtnRequest (current system) ----
    sp_qs = (
        SpareQtnRequest.objects
        .select_related("lead", "manager", "created_by")
        .filter(Q(manager=request.user) | Q(created_by=request.user))
    )

    if request.GET.get("from") and d_from:
        sp_qs = sp_qs.filter(created_at__date__gte=d_from)
    if request.GET.get("to") and d_to:
        sp_qs = sp_qs.filter(created_at__date__lte=d_to)

    sp_qs = sp_qs.order_by("-created_at", "-id")
    new_spare_rows = list(sp_qs[:200])

    # ---- (B) OLD QTN_REQUEST_OLD (legacy table) ----
    old_spare_rows = []
    try:
        user_norm = _norm_user(request.user.username)
        user_keys_norm = {user_norm}

        # username parts + first/last name bhi consider
        if request.user.username:
            for p in re.split(r"[\s_.-]+", request.user.username.strip().lower()):
                p = p.strip()
                if p:
                    user_keys_norm.add(_norm_user(p))
        if request.user.first_name:
            user_keys_norm.add(_norm_user(request.user.first_name))
        if request.user.last_name:
            user_keys_norm.add(_norm_user(request.user.last_name))
        fulln = f"{request.user.first_name} {request.user.last_name}".strip()
        if fulln:
            user_keys_norm.add(_norm_user(fulln))

        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT TOP 500 * FROM dbo.QTN_REQUEST_OLD ORDER BY 1 DESC")
            cols = [c[0] for c in cursor.description]
            rows = cursor.fetchall()

        # column candidates (table me jo ho, woh auto pick hoga)
        user_cols = ["CRM_NAME", "crm_name", "USERNAME", "username", "USER", "user", "CREATED_BY", "created_by", "BY", "by"]
        date_cols = ["QTN_DATE", "qtn_date", "DATE", "date", "CREATED_AT", "created_at", "Timestamp", "timestamp"]
        enq_cols  = ["ENQNO", "enqno", "ENQ_NO", "enq_no", "CODE", "code", "FORMAT_NO", "format_no", "FORMATE_NO", "Formate Number"]
        cat_cols  = ["CATEGORY", "category", "QTN_CATEGORY", "qtn_category", "CAT", "cat"]
        st_cols   = ["STATUS", "status"]
        rem_cols  = ["LAST_REMARK", "last_remark", "REMARKS", "remarks", "REMARK", "remark"]

        def pick(col_list):
            for c in col_list:
                if c in cols:
                    return c
            return None

        c_user = pick(user_cols)
        c_date = pick(date_cols)
        c_enq  = pick(enq_cols)
        c_cat  = pick(cat_cols)
        c_st   = pick(st_cols)
        c_rem  = pick(rem_cols)

        for r in rows:
            rec = dict(zip(cols, r))

            # user match (agar user column exist hi nahi, to skip)
            raw_user = rec.get(c_user) if c_user else ""
            raw_user_norm = _norm_user(raw_user)
            if user_keys_norm and raw_user_norm:
                if not (raw_user_norm in user_keys_norm or any(k in raw_user_norm for k in user_keys_norm)):
                    continue

            # date filter (sirf tab jab from/to selected ho)
            row_date = _parse_any_date(rec.get(c_date) if c_date else None)
            if request.GET.get("from") and d_from and row_date and row_date < d_from:
                continue
            if request.GET.get("to") and d_to and row_date and row_date > d_to:
                continue

            enq_no = rec.get(c_enq) if c_enq else ""
            category = rec.get(c_cat) if c_cat else ""
            status = rec.get(c_st) if c_st else ""
            last_remark = rec.get(c_rem) if c_rem else ""

            # template expects: sp.created_at, sp.lead.enq_no, sp.get_category_display, sp.status, sp.last_remark
            obj = SimpleNamespace(
                created_at=row_date or datetime.now().date(),
                lead=SimpleNamespace(enq_no=enq_no),
                status=str(status or "").strip() or "PENDING",
                last_remark=str(last_remark or "").strip(),
            )
            # fake get_category_display
            _cat = str(category or "").strip()
            obj.get_category_display = (lambda v=_cat: v or "OTHER")

            old_spare_rows.append(obj)

    except Exception as e:
        print("DEBUG SPARE old-table fetch error:", e)
        old_spare_rows = []

    # ---- (C) Merge (NEW + OLD) ----
    spare_rows = (new_spare_rows + old_spare_rows)[:200]

    # totals (merged)
    spare_total = len(spare_rows)
    spare_pending = sum(1 for x in spare_rows if (str(getattr(x, "status", "")).upper() == "PENDING"))

    # charts (merged)
    sp_counts_raw = Counter([str(getattr(x, "status", "")).strip() or "UNKNOWN" for x in spare_rows])

    sp_status_labels = []
    sp_status_values = []
    for code, label in SpareQtnRequest.STATUS_CHOICES:
        c = sp_counts_raw.get(code, 0) or sp_counts_raw.get(label, 0)
        if c:
            sp_status_labels.append(label)
            sp_status_values.append(c)

    if not sp_status_labels:
        sp_status_labels = ["No Spare QTN"]
        sp_status_values = [0]

    print("DEBUG SPARE username:", request.user.username, "u_norm:", u_norm, "spare_total:", spare_total)

    # IMPORTANT: empty case fallback (yehi missing tha -> NameError/blank)
    if not sp_status_labels:
        sp_status_labels = ["No Spare"]
        sp_status_values = [0]

    # ================= 4) LEAD REPORT (GOOGLE SHEET "Enq") =================
    lead_report_rows = []
    lead_report_total = 0

    try:
        sheet_key = settings.SHEET_KEY
        json_path = settings.SERVICE_JSON
        enq_tab = os.getenv("SHEET_TAB_ENQ", "Enq")

        if sheet_key and json_path and enq_tab:
            scopes = [
                "https://www.googleapis.com/auth/spreadsheets.readonly",
                "https://www.googleapis.com/auth/drive.readonly",
            ]
            creds = Credentials.from_service_account_file(json_path, scopes=scopes)
            client = gspread.authorize(creds)
            sh = client.open_by_key(sheet_key)

            try:
                ws_enq = sh.worksheet(enq_tab)
            except Exception:
                ws_enq = None
                for w in sh.worksheets():
                    if w.title.strip().lower() == enq_tab.strip().lower():
                        ws_enq = w
                        break

            if ws_enq:
                user_keys = set()

                # username + parts
                if request.user.username:
                    uname = request.user.username.strip().lower()
                    user_keys.add(uname)
                    for part in re.split(r"[\s_.-]+", uname):
                        part = part.strip()
                    if part:
                        user_keys.add(part)

                # first / last / full name
                if request.user.first_name:
                    user_keys.add(request.user.first_name.strip().lower())
                if request.user.last_name:
                    user_keys.add(request.user.last_name.strip().lower())
                full_name = (f"{request.user.first_name} {request.user.last_name}").strip()
                if full_name:
                    user_keys.add(full_name.lower())

                def _norm_key(k: str) -> str:
                    return str(k).strip().replace(" ", "").replace("_", "").replace("-", "").lower()

                def _find_key(sample_keys, candidates_norm):
                    for k in sample_keys:
                        if _norm_key(k) in candidates_norm:
                            return k
                    return None

                def normalize_enq_name(raw):
                    if not raw:
                        return ""
                    name_part = str(raw).split("(", 1)[0]
                    return name_part.strip().lower()


                def parse_timestamp(value):
                    if not value:
                        return None
                    if isinstance(value, datetime):
                        return value.date()
                    if isinstance(value, _date):
                        return value
                    s = str(value).strip()
                    if not s:
                        return None
                    for fmt in (
                        "%d/%m/%Y %H:%M:%S",
                        "%d/%m/%Y %H:%M",
                        "%Y-%m-%d %H:%M:%S",
                        "%Y-%m-%d %H:%M",
                        "%Y-%m-%d",
                    ):
                        try:
                            return datetime.strptime(s, fmt).date()
                        except Exception:
                            continue
                    return parse_date(s)

                records = ws_enq.get_all_records()
                if records:
                    sample_keys = list(records[0].keys())

                    enq_by_key = _find_key(sample_keys, {
                        "enqreceivedby", "enquiryreceivedby", "enqrecby", "receivedby", "enqreceivedbyname"
                    })

                    ts_key = _find_key(sample_keys, {
                        "timestamp", "timestamp_", "timeStamp".lower().replace(" ", ""), "timestampp",
                        "timestam", "time_stamp", "timestamp", "timestamp", "timestamp"
                    }) or _find_key(sample_keys, {"timestamp", "timestamp "})

                    # (better fallback for timestamp variants)
                    if not ts_key:
                        ts_key = _find_key(sample_keys, {"timestamp", "timestamp", "timestampp", "timeStamp".lower()})
                    if not ts_key:
                        # try common variants
                        for k in sample_keys:
                            if _norm_key(k) in ("timestamp", "timestamp", "timestamp", "timestamp"):
                                ts_key = k
                                break

                    # Main loop
                    for rec in records:
                        sheet_enq_by = (rec.get(enq_by_key, "") if enq_by_key else "") or ""
                        name_norm = normalize_enq_name(sheet_enq_by)

                        # user-wise match
                        if user_keys:
                            if not (name_norm in user_keys or any(k in name_norm for k in user_keys)):
                                continue

                        row_ts_raw = (rec.get(ts_key, "") if ts_key else "") or \
                                     rec.get("Timestamp", "") or rec.get("Time Stamp", "") or rec.get("Time stamp", "")
                        row_date = parse_timestamp(row_ts_raw)

                        if d_from and row_date and row_date < d_from:
                            continue
                        if d_to and row_date and row_date > d_to:
                            continue

                        lead_report_rows.append({
                            "timestamp":          row_ts_raw,
                            "enq_received_by":    sheet_enq_by,
                            "designation":        rec.get("Designation", ""),
                            "company_name":       rec.get("Company Name", ""),
                            "address":            rec.get("Address", ""),
                            "station":            rec.get("Station", ""),
                            "state":              rec.get("State", ""),
                            "contact_person":     rec.get("Contact Person", ""),
                            "contact_number":     rec.get("Contact Number", ""),
                            "email":              rec.get("Email", ""),
                            "enq_for":            rec.get("Enq For", ""),
                            "remarks":            rec.get("Remarks", ""),
                            "format_no":          rec.get("Formate Number", ""),
                            "allot_person":       rec.get("Allot Person", ""),
                            "current_user":       rec.get("Current USER", ""),
                            "current_type":       rec.get("Current Type", ""),
                            "last_mkt_foll_date": rec.get("Last Mkt Foll Date", ""),
                            "last_mkt_remarks":   rec.get("Last Mkt Remarks", ""),
                        })
                    print("ENQ DEBUG keys:", list(records[0].keys()))
                    print("ENQ DEBUG enq_by_key:", enq_by_key, "ts_key:", ts_key, "user_keys:", user_keys)

        lead_report_total = len(lead_report_rows)

    except Exception as e:
        print("FOLLOWUP Lead Report sheet error:", e)
        lead_report_rows = []
        lead_report_total = 0


    # Lead status pie (Current Type)
    lead_status_labels = []
    lead_status_values = []
    if lead_report_rows:
        lead_counts_raw = Counter()
        for r in lead_report_rows:
            key = (r.get("current_type") or "").strip() or "No Status"
            lead_counts_raw[key] += 1
        for k, v in lead_counts_raw.items():
            lead_status_labels.append(k)
            lead_status_values.append(v)
    
    df = get_daily_followup_from_sheet(
        user=request.user,
        from_date=d_from,
        to_date=d_to,
    )


    # ================= 5) CONTEXT =================
    ctx = {
        "filters": {"from": from_str, "to": to_str},
        "entries": qs,
        "labels": json.dumps(labels),
        "call_values": json.dumps(call_values),
        "time_values": json.dumps(time_values),

        "crm_sr_total": crm_sr_total,
        "crm_sr_open": crm_sr_open,
        "crm_sr_done": crm_sr_done,
        "spare_total": spare_total,
        "spare_pending": spare_pending,
        "lead_report_total": lead_report_total,

        # detail tables
        "sr_rows": sr_rows,
        "spare_rows": spare_rows,
        "lead_report_rows": lead_report_rows,

        # pie chart data
        "sr_status_labels": json.dumps(sr_status_labels),
        "sr_status_values": json.dumps(sr_status_values),
        "sp_status_labels": json.dumps(sp_status_labels),
        "sp_status_values": json.dumps(sp_status_values),
        "lead_status_labels": json.dumps(lead_status_labels),
        "lead_status_values": json.dumps(lead_status_values),

        # Daily Followup (Google Sheet)
        "daily_followup_rows": df["rows"],
        "df_total": df.get("total", 0),
        "df_status_labels": df["status_labels"],
        "df_status_values": df["status_values"],
        "df_type_labels": df["type_labels"],
        "df_type_values": df["type_values"],
        "df_stage_labels": df["stage_labels"],
        "df_stage_values": df["stage_values"],
    }

    return render(request, "leads_app/followup_dashboard.html", ctx)

@login_required
def followup_pdf(request):
    if request.method != "POST":
        return redirect("followup_dashboard")

    from_str = request.POST.get("from") or ""
    to_str   = request.POST.get("to") or ""

    # ===== FOLLOWUP ENTRIES (same logic as dashboard view) =====
    entries_qs = FollowupEntry.objects.filter(user=request.user)
    if from_str:
        entries_qs = entries_qs.filter(date__gte=from_str)
    if to_str:
        entries_qs = entries_qs.filter(date__lte=to_str)
    entries_qs = entries_qs.order_by("date")

    labels      = [e.date.strftime("%d-%b") for e in entries_qs]
    call_values = [e.total_call or 0 for e in entries_qs]
    time_values = [
        (e.call_hr or 0) * 60 + (e.call_min or 0) + ((e.call_sec or 0) / 60.0)
        for e in entries_qs
    ]

    # ===== SERVICE REQUEST / LEAD / SPARE DATA =====
    # Yahan wohi queries likho jo aap followup_dashboard view me use kar rahe ho.
    # Example (apne models/filters ke hisab se adjust karo):

    sr_rows = ServiceRequest.objects.filter(created_by=request.user)
    if from_str:
        sr_rows = sr_rows.filter(created_at__date__gte=from_str)
    if to_str:
        sr_rows = sr_rows.filter(created_at__date__lte=to_str)

    crm_sr_total = sr_rows.count()
    crm_sr_open  = sr_rows.filter(status__in=["PENDING", "HOLD", "UNDER PROCESS"]).count()
    crm_sr_done  = sr_rows.filter(status__in=["DONE", "CLOSED"]).count()

    spare_rows = SpareQuotation.objects.filter(created_by=request.user)
    if from_str:
        spare_rows = spare_rows.filter(created_at__date__gte=from_str)
    if to_str:
        spare_rows = spare_rows.filter(created_at__date__lte=to_str)

    spare_total   = spare_rows.count()
    spare_pending = spare_rows.filter(status="PENDING").count()

    # lead_report_rows, etc. – yahan bhi same tarah se le aao
    # from_str / to_str ke hisab se jo bhi aap dashboard me kar rahe ho

    # ===== CHART IMAGES (base64) – form se aa rahi hain =====
    sr_pie   = request.POST.get("sr_pie")   or ""
    sr_bar   = request.POST.get("sr_bar")   or ""
    sp_pie   = request.POST.get("sp_pie")   or ""
    lead_pie = request.POST.get("lead_pie") or ""
    lead_bar = request.POST.get("lead_bar") or ""

    context = {
        "filters": {"from": from_str, "to": to_str},

        "entries": entries_qs,
        "labels": labels,
        "call_values": call_values,
        "time_values": time_values,

        "sr_rows": sr_rows,
        "crm_sr_total": crm_sr_total,
        "crm_sr_open": crm_sr_open,
        "crm_sr_done": crm_sr_done,

        "spare_rows": spare_rows,
        "spare_total": spare_total,
        "spare_pending": spare_pending,

        # lead_report_rows, etc. bhi yahan add karo

        # charts base64
        "sr_pie": sr_pie,
        "sr_bar": sr_bar,
        "sp_pie": sp_pie,
        "lead_pie": lead_pie,
        "lead_bar": lead_bar,
    }

    html_string = render_to_string("followup_pdf.html", context)

    response = HttpResponse(content_type="application/pdf")
    # inline → browser me preview open hoga
    response["Content-Disposition"] = 'inline; filename="followup-dashboard.pdf"'

    HTML(string=html_string, base_url=request.build_absolute_uri()).write_pdf(response)
    return response

@login_required
@require_http_methods(["POST"])
def spare_qtn_decision(request, lead_id: int):
    
    sp_id    = request.POST.get("spq_id")
    decision = (request.POST.get("decision") or "").upper().strip()
    remark   = (request.POST.get("remarks") or "").strip()

    sp = get_object_or_404(SpareQtnRequest, id=sp_id, lead_id=lead_id)

    if sp.manager and sp.manager != request.user:
        return HttpResponseForbidden("Not allowed")

    if decision not in ("APPROVE", "REJECT"):
        return redirect("sm_dashboard")

    crm_user = sp.created_by                     
    manager  = request.user                      
    manager_name = manager.get_full_name() or manager.username

    if decision == "APPROVE":
        sp.status = "APPROVED"
        sp.last_remark = remark
        sp.save(update_fields=["status", "last_remark", "updated_at"])

        # 1) Manager decision log 
        Interaction.objects.create(
            lead=sp.lead,
            created_by=manager,
            remarks=f"[SPQTN_APPROVED:{sp.category}] {remark}",
        )

        # 2) QTN dashboard 
        parts = [
            f"[QTN] Spare quotation approved for {sp.category}",
        ]
        if crm_user:
            parts.append(
                f"Requested by: {crm_user.get_full_name() or crm_user.username}"
            )
        parts.append(f"Approved by: {manager_name}")

        if sp.last_remark:
            parts.append(sp.last_remark)

        qtn_text = " | ".join(parts)

        Interaction.objects.create(
            lead=sp.lead,
            created_by=crm_user or manager,   
            remarks=qtn_text,
        )

        # 3) Lead ko QTN_REQ pipeline me shift karo
        sp.lead.status = "QTN_REQ"
        if not sp.lead.disp_date:
            sp.lead.disp_date = timezone.now()
        sp.lead.save(update_fields=["status", "disp_date"])

    else:  
        sp.status = "REJECTED"
        sp.last_remark = remark
        sp.save(update_fields=["status", "last_remark", "updated_at"])

        Interaction.objects.create(
            lead=sp.lead,
            created_by=manager,
            remarks=f"[SPQTN_REJECT:{sp.category}] {remark}",
        )

    return redirect("sm_dashboard")

@login_required
def cem_dashboard(request):
    """
    CEM master dashboard:
    - Default: ALL CRM_EXEC ka combined view
    - Filter: ?crm=username => sirf us CRM ka data
    """
    from_str = request.GET.get("from") or ""
    to_str   = request.GET.get("to") or ""
    crm_username = (request.GET.get("crm") or "").strip()

    # ---- CRM users list (Role = CRM_EXEC) ----
    crm_users = (
        User.objects.filter(userprofile__role="CRM_EXEC", is_active=True)
        .order_by("first_name", "username")
        .distinct()
    )

    # ---- Date parse ----
    d_from = parse_date(from_str) if from_str else None
    d_to   = parse_date(to_str) if to_str else None

    # ---- Selected CRM (optional) ----
    target_user = None
    if crm_username:
        target_user = crm_users.filter(username=crm_username).first()

    # =================================================================
    # 1) RECENT FOLLOWUPS (FollowupEntry) – COMBINED
    # =================================================================
    fu_qs = FollowupEntry.objects.all().select_related("user")

    if target_user:
        fu_qs = fu_qs.filter(user=target_user)

    if d_from:
        fu_qs = fu_qs.filter(date__gte=d_from)
    if d_to:
        fu_qs = fu_qs.filter(date__lte=d_to)

    fu_qs = fu_qs.order_by("date")

    fu_labels = [e.date.strftime("%d-%b") for e in fu_qs]
    fu_call_values = [e.total_call or 0 for e in fu_qs]
    fu_time_values = [
        (e.call_hr or 0) * 60
        + (e.call_min or 0)
        + ((e.call_sec or 0) / 60.0)
        for e in fu_qs
    ]

    # =================================================================
    # 2) SERVICE REQUESTS – COMBINED
    # =================================================================
    sr_qs = (
        ServiceRequest.objects.all()
        .select_related("lead", "zone", "assigned_to", "created_by")
    )

    # agar specific CRM select kiya ho to uske SR (created_by) dikhayenge
    if target_user:
        sr_qs = sr_qs.filter(created_by=target_user)

    if d_from:
        sr_qs = sr_qs.filter(created_at__date__gte=d_from)
    if d_to:
        sr_qs = sr_qs.filter(created_at__date__lte=d_to)

    sr_qs = sr_qs.order_by("-created_at")

    crm_sr_total = sr_qs.count()
    crm_sr_open  = sr_qs.filter(status__in=["PENDING", "UNDER PROCESS", "HOLD"]).count()
    crm_sr_done  = sr_qs.filter(status="DONE").count()

    sr_rows = sr_qs

    sr_status_counter = Counter()
    for s in sr_qs:
        st = (s.status or "UNKNOWN").upper()
        sr_status_counter[st] += 1
    sr_status_labels = list(sr_status_counter.keys())
    sr_status_values = [sr_status_counter[k] for k in sr_status_labels]

    # =================================================================
    # 3) SPARE QTN REQUESTS – COMBINED
    # =================================================================
    spare_qs = SpareQtnRequest.objects.all().select_related("lead", "created_by")

    if target_user:
        spare_qs = spare_qs.filter(created_by=target_user)

    if d_from:
        spare_qs = spare_qs.filter(created_at__date__gte=d_from)
    if d_to:
        spare_qs = spare_qs.filter(created_at__date__lte=d_to)

    spare_qs = spare_qs.order_by("-created_at")

    spare_rows   = spare_qs
    spare_total  = spare_qs.count()
    spare_pending = spare_qs.filter(status="PENDING").count()

    sp_status_counter = Counter()
    for sp in spare_qs:
        st = (sp.status or "UNKNOWN").upper()
        sp_status_counter[st] += 1
    sp_status_labels = list(sp_status_counter.keys())
    sp_status_values = [sp_status_counter[k] for k in sp_status_labels]

    # =================================================================
    # 4) DAILY FOLLOWUP REPORT (GOOGLE SHEET) – COMBINED
    #    get_daily_followup_from_sheet already likha hai
    # =================================================================
    df = get_daily_followup_from_sheet(
        user=target_user,   # None => ALL CRM ka data
        from_date=d_from,
        to_date=d_to,
    )

    # =================================================================
    # 5) NEW LEADS (ENQ SHEET – RECEIVED BY YOU) – COMBINED
    # =================================================================
    lead_report_rows = []

    try:
        sheet_key = settings.SHEET_KEY
        json_path = settings.SERVICE_JSON
        enq_tab   = os.getenv("SHEET_TAB_ENQ", "Enq")

        if sheet_key and json_path and enq_tab:
            scopes = [
                "https://www.googleapis.com/auth/spreadsheets.readonly",
                "https://www.googleapis.com/auth/drive.readonly",
            ]
            creds  = Credentials.from_service_account_file(json_path, scopes=scopes)
            client = gspread.authorize(creds)
            sh     = client.open_by_key(sheet_key)
            ws     = sh.worksheet(enq_tab)
            records = ws.get_all_records()

            import re

            def norm_name(val: str) -> str:
                s = str(val or "").strip().lower()
                return re.sub(r"[\s_.-]+", "", s)

            # sirf tab use होगा jab CRM filter select u_norm
            user_keys = set()
            has_user_rows = False
            for rec in ws_enq.get_all_records():
                sheet_enq_by = rec.get("Enq Received by", "") or ""
                name_norm = normalize_enq_name(sheet_enq_by)
                if name_norm in user_keys:
                    has_user_rows = True
                    
                    break
            if target_user:
                candidates = [
                    getattr(target_user, "username", ""),
                    getattr(target_user, "first_name", ""),
                    getattr(target_user, "last_name", ""),
                    (f"{target_user.first_name} {target_user.last_name}").strip(),
                ]
                for c in candidates:
                    if c:
                        user_keys.add(norm_name(c))

            def parse_ts_to_date(value):
                if not value:
                    return None
                if isinstance(value, datetime):
                    return value.date()
                s = str(value).strip()
                if not s:
                    return None
                for fmt in (
                    "%d/%m/%Y %H:%M:%S",
                    "%d-%m-%Y %H:%M:%S",
                    "%d/%m/%Y",
                    "%d-%m-%Y",
                    "%Y-%m-%d %H:%M:%S",
                    "%Y-%m-%d",
                ):
                    try:
                        return datetime.strptime(s, fmt).date()
                    except Exception:
                        continue
                return None

            for rec in records:
                # ---------- CRM filter (Enq Received by) ----------
                sheet_enq_by = (
                    rec.get("Enq Received by", "")
                    or rec.get("Enq received by", "")
                    or ""
                )
                if user_keys:
                    if norm_name(sheet_enq_by) not in user_keys:
                        continue

                # ---------- Date filter (Timestamp) ----------
                ts_raw = (
                    rec.get("Timestamp", "")
                    or rec.get("Time Stamp", "")
                    or rec.get("Time stamp", "")
                )
                row_date = parse_ts_to_date(ts_raw)
                if d_from and row_date and row_date < d_from:
                    continue
                if d_to and row_date and row_date > d_to:
                    continue

                # ---------- Row map ----------
                lead_report_rows.append({
                    "timestamp":          ts_raw,
                    "enq_received_by":    sheet_enq_by,
                    "designation":        rec.get("Designation", ""),
                    "company_name":       rec.get("Company Name", ""),
                    "address":            rec.get("Address", ""),
                    "station":            rec.get("Station", ""),
                    "state":              rec.get("State", ""),
                    "contact_person":     rec.get("Contact Person", ""),
                    "contact_number":     rec.get("Contact Number", ""),
                    "email":              rec.get("Email", ""),
                    "enq_for":            rec.get("Enq For", ""),
                    "remarks":            rec.get("Remarks", ""),
                    "format_no":          rec.get("Formate Number", "") or rec.get("Format Number", ""),
                    "allot_person":       rec.get("Allot Person", ""),
                    "current_user":       rec.get("Current USER", ""),
                    "current_type":       rec.get("Current Type", ""),
                    "last_mkt_foll_date": rec.get("Last Mkt Foll Date", ""),
                    "last_mkt_remarks":   rec.get("Last Mkt Remarks", ""),
                })

    except Exception as e:
        print("CEM LEAD REPORT sheet error:", e)
        lead_report_rows = []

    # =================================================================
    # 6) CONTEXT
    # =================================================================
    ctx = {
        "filters": {"from": from_str, "to": to_str},
        "crm_users": crm_users,
        "selected_crm": target_user,

        # Followup Scorecard + Recent Followups table
        "labels": json.dumps(fu_labels),
        "call_values": json.dumps(fu_call_values),
        "time_values": json.dumps(fu_time_values),
        "entries": fu_qs,

        # Service Requests
        "crm_sr_total": crm_sr_total,
        "crm_sr_open": crm_sr_open,
        "crm_sr_done": crm_sr_done,
        "sr_rows": sr_rows,
        "sr_status_labels": json.dumps(sr_status_labels),
        "sr_status_values": json.dumps(sr_status_values),

        # Spare Qtn
        "spare_total": spare_total,
        "spare_pending": spare_pending,
        "spare_rows": spare_rows,
        "sp_status_labels": json.dumps(sp_status_labels),
        "sp_status_values": json.dumps(sp_status_values),
        "sp_cat_labels": json.dumps(sp_cat_labels),
        "sp_cat_values": json.dumps(sp_cat_values),

        # Daily Followup (Google Sheet)
        "daily_followup_rows": df["rows"],
        "df_total": df.get("total", 0),
        "df_status_labels": json.dumps(df["status_labels"]),
        "df_status_values": json.dumps(df["status_values"]),
        "df_type_labels": json.dumps(df["type_labels"]),
        "df_type_values": json.dumps(df["type_values"]),
        "df_stage_labels": json.dumps(df["stage_labels"]),
        "df_stage_values": json.dumps(df["stage_values"]),

        # New Leads (Enq Sheet – Received by You)
        "lead_report_rows": lead_report_rows,
    }

    return render(request, "leads_app/cem_dashboard.html", ctx)