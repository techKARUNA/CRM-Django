import random
from datetime import timedelta, date

from django.core.management.base import BaseCommand
from django.contrib.auth.models import User
from django.utils import timezone

from leads_app.models import (
    Team, ServiceCategory, Lead, Interaction,
    ServiceRequest, SpareQtnRequest, FollowupEntry
)

class Command(BaseCommand):
    help = "Seed demo data for portfolio (safe dummy data)"

    def handle(self, *args, **options):
        # ---------- 1) Teams ----------
        team_names = ["North", "South", "East", "West"]
        teams = {}
        for n in team_names:
            obj, _ = Team.objects.get_or_create(name=n)
            teams[n] = obj

        # ---------- 2) Service Categories ----------
        cat_defs = [("RO", "RO / WTP"), ("PACKAGING", "Packaging"), ("LAB", "Lab")]
        categories = {}
        for code, name in cat_defs:
            obj, _ = ServiceCategory.objects.get_or_create(code=code, name=name)
            categories[code] = obj

        # ---------- 3) Users (profiles auto create by signal) ----------
        def ensure_user(username, email, password, role, team_list=None, sm_cat_codes=None, is_superuser=False):
            u, created = User.objects.get_or_create(username=username, defaults={"email": email})
            if created:
                u.set_password(password)
            if is_superuser:
                u.is_staff = True
                u.is_superuser = True
            u.save()

            prof = u.userprofile
            prof.role = role
            prof.save()

            if team_list:
                prof.teams.set([teams[t] for t in team_list])

            if sm_cat_codes:
                prof.sm_categories.set([categories[c] for c in sm_cat_codes])

            return u

        admin = ensure_user("admin_demo", "admin@demo.com", "Admin@12345", "ADMIN", is_superuser=True)

        crm1 = ensure_user("crm_1", "crm1@demo.com", "Demo@12345", "CRM_EXEC", team_list=["North"])
        crm2 = ensure_user("crm_2", "crm2@demo.com", "Demo@12345", "CRM_EXEC", team_list=["South"])

        sm_ro  = ensure_user("sm_ro",  "smro@demo.com",  "Demo@12345", "SERVICE_MANAGER", team_list=["North"], sm_cat_codes=["RO"])
        sm_pkg = ensure_user("sm_pkg", "smpkg@demo.com", "Demo@12345", "SERVICE_MANAGER", team_list=["South"], sm_cat_codes=["PACKAGING"])
        sm_lab = ensure_user("sm_lab", "smlab@demo.com", "Demo@12345", "SERVICE_MANAGER", team_list=["East"],  sm_cat_codes=["LAB"])

        # ---------- 4) Leads ----------
        states = ["Delhi", "Maharashtra", "Gujarat", "UP", "MP"]
        cities = ["Sample City A", "Sample City B", "Sample City C"]
        lead_types = ["RO Plant", "Packaging Line", "Lab Setup", "Service", "Spare Enquiry"]
        statuses = ["NEW", "ASSIGNED", "CALLED", "FOLLOWUP", "CLOSED"]

        today = date.today()

        leads = []
        for i in range(1, 41):  # 40 demo leads
            t = random.choice(list(teams.values()))
            enq = f"DEMO-{i:04d}"

            disp = today - timedelta(days=random.randint(0, 120))

            lead, _ = Lead.objects.get_or_create(
                enq_no=enq,
                defaults={
                    "team": t,
                    "name": f"Demo Client {i}",
                    "address": f"Street {i}, Demo Area",
                    "city": random.choice(cities),
                    "district": "Demo District",
                    "state": random.choice(states),
                    "mobile": f"90000{random.randint(10000, 99999)}",
                    "date_raw": disp.strftime("%d/%m/%Y"),
                    "disp_date": disp,
                    "month_year": disp.strftime("%b-%Y"),
                    "total_year": str(random.randint(0, 5)),
                    "type": random.choice(lead_types),
                    "capacity": random.choice(["250 LPH", "500 LPH", "1000 LPH", "2000 LPH"]),
                    "mwp": random.choice(["Yes", "No"]),
                    "status": random.choice(statuses),
                    "sheet_etag": "demo",
                }
            )
            leads.append(lead)

            # interactions (remarks/history)
            for j in range(random.randint(0, 3)):
                Interaction.objects.create(
                    lead=lead,
                    created_by=random.choice([crm1, crm2]),
                    remarks=random.choice([
                        "Called - shared brochure",
                        "Client asked for pricing",
                        "Follow-up scheduled",
                        "Interested in AMC",
                        "Requested service visit"
                    ])
                )

        # ---------- 5) Service Requests (tickets) ----------
        machines = ["RO", "PKG", "LAB", "OTH"]
        call_types = ["IN", "OUT"]
        cust_types = ["W", "NW"]
        sr_statuses = ["PENDING", "UNDER PROCESS", "HOLD", "DONE"]

        sms = [sm_ro, sm_pkg, sm_lab]
        for k in range(1, 16):  # 15 service requests
            lead = random.choice(leads)
            assigned = random.choice(sms)

            ServiceRequest.objects.create(
                FORMAT_NO=f"SR-DEMO-{k:04d}",
                lead=lead,
                client_name=lead.name or "Demo Client",
                client_mobile=lead.mobile,
                zone=lead.team,
                call_type=random.choice(call_types),
                customer_type=random.choice(cust_types),
                machine=random.choice(machines),
                machine_details="Demo machine details / serial / installation notes",
                created_by=random.choice([crm1, crm2]),
                assigned_to=assigned,
                issue=random.choice(["Leakage", "Low pressure", "Pump noise", "Sensor issue"]),
                remarks="Demo ticket created from CRM dashboard",
                deadline=today + timedelta(days=random.randint(1, 10)),
                status=random.choice(sr_statuses),
                crm_name=random.choice([crm1.username, crm2.username]),
                allot_username=assigned.username,
            )

        # ---------- 6) Spare Quotation Requests ----------
        spare_categories = ["RO", "PACKAGING", "LAB"]
        spare_statuses = ["PENDING", "APPROVED", "REJECTED"]

        for s in range(1, 11):  # 10 spare QTN
            lead = random.choice(leads)
            cat = random.choice(spare_categories)

            # map manager by cat
            manager = sm_ro if cat == "RO" else sm_pkg if cat == "PACKAGING" else sm_lab

            SpareQtnRequest.objects.create(
                lead=lead,
                category=cat,
                status=random.choice(spare_statuses),
                created_by=random.choice([crm1, crm2]),
                manager=manager,
                last_remark=random.choice([
                    "Need spare parts price",
                    "Share availability timeline",
                    "Customer asked for discount",
                    "Approved - proceed quotation"
                ])
            )

        # ---------- 7) Followup Entries ----------
        for u in [crm1, crm2]:
            for d in range(0, 7):  # last 7 days
                FollowupEntry.objects.get_or_create(
                    user=u,
                    date=today - timedelta(days=d),
                    defaults={
                        "total_call": random.randint(5, 25),
                        "call_hr": random.randint(0, 2),
                        "call_min": random.randint(0, 59),
                        "call_sec": random.randint(0, 59),
                    }
                )

        self.stdout.write(self.style.SUCCESS("Seed complete: demo users/teams/leads/tickets created."))

        self.stdout.write("\nDemo logins:")
        self.stdout.write("admin_demo / Admin@12345")
        self.stdout.write("crm_1 / Demo@12345")
        self.stdout.write("crm_2 / Demo@12345")
        self.stdout.write("sm_ro / Demo@12345")
        self.stdout.write("sm_pkg / Demo@12345")
        self.stdout.write("sm_lab / Demo@12345")
