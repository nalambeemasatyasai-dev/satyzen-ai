# External Credentials & API Configuration Guide

Satyzen AI never stores fake integrations or exposes API keys to the frontend. Follow these step-by-step instructions to connect external services in `backend/.env`.

---

## 1. Groq AI API Key (`GROQ_API_KEY`) — Required for AI Chat & Workflow Planning

1. Visit [https://console.groq.com/keys](https://console.groq.com/keys) and sign in (free tier available).
2. Click **Create API Key**, name it `Satyzen AI`, and copy the key starting with `gsk_...`.
3. Open `backend/.env` and set:
   ```env
   GROQ_API_KEY=gsk_your_copied_key_here
   GROQ_DEFAULT_MODEL=llama-3.3-70b-versatile
   ```
4. Restart the FastAPI backend so the new environment variable is loaded.

---

## 2. Google OAuth 2.0 (`GOOGLE_CLIENT_ID` & `GOOGLE_CLIENT_SECRET`) — Required for Gmail & Google Calendar

1. Go to the [Google Cloud Console](https://console.cloud.google.com/).
2. Create a new project (e.g., **Satyzen AI**).
3. Navigate to **APIs & Services -> Library** and enable:
   - **Gmail API**
   - **Google Calendar API**
4. Navigate to **APIs & Services -> OAuth consent screen**:
   - Choose **External** (for personal testing) or **Internal** (for Google Workspace).
   - Add your email under **Test users** if the app is in Testing mode.
   - Add scopes: `userinfo.email`, `userinfo.profile`, `gmail.readonly`, `gmail.compose`, `calendar.readonly`, `calendar.events`.
5. Navigate to **APIs & Services -> Credentials -> Create Credentials -> OAuth client ID**:
   - Application type: **Web application**
   - Authorized redirect URI:
     ```
     http://localhost:8000/api/v1/integrations/google/callback
     ```
6. Copy the **Client ID** and **Client Secret** into `backend/.env`:
   ```env
   GOOGLE_CLIENT_ID=1234567890-abc.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=GOCSPX-your_secret_here
   GOOGLE_REDIRECT_URI=http://localhost:8000/api/v1/integrations/google/callback
   ```
7. Restart the backend, open the Satyzen AI web app -> **Integrations**, and click **Connect Google Account**.

---

## 3. Security Keys (`JWT_SECRET_KEY` & `ENCRYPTION_KEY`)

Generate strong production secrets using Python in PowerShell:
```powershell
cd "e:\Satyzen AI\backend"
.\.venv\Scripts\python.exe -c "import secrets; from cryptography.fernet import Fernet; print('JWT_SECRET_KEY=' + secrets.token_urlsafe(48)); print('ENCRYPTION_KEY=' + Fernet.generate_key().decode())"
```
Paste both lines into `backend/.env`.
