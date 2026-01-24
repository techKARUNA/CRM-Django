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
Add screenshots in `/screenshots` and update the links below:
- `screenshots/main-dashboard.png`
- `screenshots/service-requests.png`
- `screenshots/qtn-dashboard.png`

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
