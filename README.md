# 🚀 Jira to Keeping Automated Time Sync

An automated pipeline that bridges Atlassian Jira (via Rovo AI) and Keeping to bulk-sync time entries in seconds.

---

## 📌 Architecture Overview

Atlassian Jira ──(1. Rovo Prompt)──> Rovo AI Assistant
                                        │
                                        │ (2. Generates mapped JSON)
                                        ▼
Keeping Time Tracker <──(4. Bulk Upload)── upload_hours.py (Python)

---

## 🛠️ Setup Instructions

### 1. Prerequisites
- Python 3.8+
- Active Keeping Account with API Access

### 2. Installation
Clone this repository and install the dependencies:
git clone https://github.com/YOUR_USERNAME/jira-to-keeping-sync.git
cd jira-to-keeping-sync
pip install requests python-dotenv

### 3. Environment Configuration
Create a `.env` file in the root directory:
KEEPING_ORG_ID="51330"
KEEPING_API_TOKEN="your_personal_access_token_here"

> Security Warning: Never commit your .env file to Git. It is included in .gitignore by default.

---

## 💡 How to Use

### Step 1: Run the Rovo Prompt
1. Open Rovo AI in Jira or Confluence.
2. Paste the standard Rovo Prompt (found in our team Confluence page).
3. Answer Rovo's interactive questions regarding:
   - Date range (e.g., "last week", "September")
   - Unmapped projects or tickets without a project
   - Off-Jira tasks (sick leave, vacations, internal syncs)
4. Copy the generated JSON block from Rovo.

### Step 2: Save the JSON Data
Paste the copied JSON into a file named `input.json` in the same directory as the script.

### Step 3: Run the Sync Script
Execute the Python script to push your entries to Keeping:
python upload_hours.py

---

## ⚙️ How It Works

1. load_dotenv(): Loads your credentials safely without hardcoding them into source code.
2. load_entries_from_file(): Reads input.json, verifying structure and formatting.
3. upload_time_entries(): Iterates through each entry and fires a POST request to Keeping's /v1/{org_id}/time-entries endpoint.
4. Rate Limit Safety: Includes a short delay (time.sleep(0.5)) between requests to respect Keeping's rate limit guidelines.

---

## 📄 Example Input JSON (input.json)

[
  {
    "project_id": 518369,
    "task_id": 300109,
    "date": "2026-09-21",
    "hours": 8,
    "note": "EE-16133: Create new custom GC click endpoint"
  }
]