# CRM & Analytics Dashboard — Django (Demo)

A role-based CRM and analytics web application built in **Django** to demonstrate end-to-end workflow tracking and dashboarding (Leads, Service Requests, Spare Quotation Requests) with interactive filters and charts.

> **Disclaimer:** This repository is a **demo version** recreated with **dummy data** for portfolio purposes. It does not contain any real company data or production configuration.

## Key Modules
- **Main CRM Dashboard**
  - Team-wise lead summary
  - Client age bucket analysis (Under 1 year / 1–3 years / 3+ years)
  - Assigned leads table with updates/history and search filters

- **Service Request Status**
  - Ticket list with status flow (Pending / Under Process / Done)
  - Deadlines, assignment, remarks tracking

- **Spare Quotation Request Tracking**
  - Request listing and decision workflow (Approve/Reject)
  - Status and remarks logging

- **Admin / Role Views**
  - Different dashboards based on user role (CRM / Service / Admin)

## Tech Stack
- **Backend:** Django
- **DB (Demo):** SQLite
- **Charts:** Chart.js
- **Frontend:** Django Templates + HTML/CSS/JS

## Screenshots

### Main CRM Dashboard
![CRM Dashboard](screenshots/crmpg.png)
![CRM Dashboard](screenshots/crmpg2.png)
![CRM Dashboard](screenshots/crmpg3.png)
![CRM Dashboard](screenshots/crmreport.png)
![CRM Dashboard](screenshots/crmreport2.png)
![CRM Dashboard](screenshots/crmreport3.png)

### Service Request Status
![Service Requests](screenshots/servicepg.png)

### Spare Quotation Dashboard
![Spare Qtn Req](screenshots/qtnpg.png)

### Admin Dashboard
![Admin Dashboard](screenshots/adminlogin.png)
![Admin Dashboard](screenshots/adminpg.png)
![Admin Dashboard](screenshots/adminteampg.png)
![Admin Dashboard](screenshots/loginpg.png)

## Run Locally (Demo)
```bash
git clone https://github.com/techKARUNA/CRM-Django.git
cd CRM-Django
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
