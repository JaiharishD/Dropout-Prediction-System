# AI Dropout Prediction System

Full-stack web application for predicting student dropout risk using a Flask backend and a simple dashboard frontend.

## Tech Stack
- Backend: Python + Flask
- ML Model: Random Forest (scikit-learn)
- Frontend: HTML/CSS/JavaScript
- Dataset: CSV file with attendance, marks, fee status

## Project Structure
```text
backend/
  app.py
  model.py
  requirements.txt
  data/
    student_data.csv
frontend/
  index.html
  style.css
  app.js
README.md
```

## Features
1. Load dataset and train model
2. Upload separate CSV files (attendance, marks, fees)
3. Auto data cleaning + merging (Pandas)
4. Student input form (attendance, marks, fee status)
5. Dropout risk prediction (Low / Medium / High)
6. Dashboard with results, risk distribution graph, and color-coded students table
7. Alert for High risk students

## API Endpoints
- `GET /api/health`
- `POST /api/train`
- `POST /api/upload-datasets` (multipart form upload)
- `POST /api/predict`
- `GET /api/students`
- `GET /api/risk-distribution`
- `GET /api/upload-status`

## Upload Format (Demo)
Upload 3 files from the dashboard:

1. Attendance file: must include `student_id` + attendance column (`attendance` / `attendance_percent` etc.)
2. Marks file: must include `student_id` + marks column (`marks` / `score` / `grade`)
3. Fees file: must include `student_id` + fee status column (`fee_status` / `fees` / `payment_status`)

Optional:
- If any uploaded file includes `dropout` (or `label`/`target`) with both 0 and 1 classes, model trains on uploaded data.
- Otherwise, model trains on default dataset and predicts on uploaded merged records.

Sample upload files are available in:
- `backend/data/demo_upload/attendance.csv`
- `backend/data/demo_upload/marks.csv`
- `backend/data/demo_upload/fees.csv`

## Run Locally
1. Create and activate a virtual environment:
   - Windows PowerShell:
     ```powershell
     python -m venv .venv
     .\.venv\Scripts\Activate.ps1
     ```
2. Install dependencies:
   ```powershell
   pip install -r backend/requirements.txt
   ```
3. Start the app:
   ```powershell
   python backend/app.py
   ```
4. Open in browser:
   - [http://127.0.0.1:5000](http://127.0.0.1:5000)
