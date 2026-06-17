import csv
import io
import os
import tempfile
import time
from typing import List, Dict

from fastapi import FastAPI, UploadFile, File, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
import pandas as pd

app = FastAPI(
    title="Hackathon RSVP & Attendance Tracker",
    description="A local API to track hackathon attendees using in-memory data structures.",
    version="1.0.0"
)

# Configure CORS so a local HTML file can communicate with it
# Allowing all origins for local development purposes
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  
    allow_credentials=True,
    allow_methods=["*"],  
    allow_headers=["*"],  
)

# --- In-Memory Data Structures ---

# 1. Array (list) for maintaining the overall roster.
# Useful for ordering and exporting data.
# Example entry: {"Name": "John Doe", "Roll Number": "101", "Status": "Absent"}
roster_list: List[Dict[str, str]] = []

# 2. Hash Map (dictionary) for O(1) lookups by Roll Number.
# Maps Roll Number (str) -> reference to the dictionary object in roster_list.
# Updating the dict here instantly reflects in roster_list.
roster_map: Dict[str, Dict[str, str]] = {}


# --- Pydantic Models ---

class WalkInStudent(BaseModel):
    name: str
    roll_number: str

class CheckInRequest(BaseModel):
    roll_number: str


# --- Endpoints ---

@app.post("/upload-csv", status_code=status.HTTP_201_CREATED)
async def upload_csv(file: UploadFile = File(...)):
    """
    Accepts a CSV file (Name, Roll Number), parses it, and populates both the Hash Map and Array.
    """
    if not file.filename.endswith('.csv'):
        raise HTTPException(status_code=400, detail="Only CSV files are allowed.")
    
    content = await file.read()
    try:
        # Decode bytes to string and parse as CSV
        decoded_content = content.decode('utf-8')
        csv_reader = csv.DictReader(io.StringIO(decoded_content))
        
        # Ensure the expected columns exist
        if not csv_reader.fieldnames or 'Name' not in csv_reader.fieldnames or 'Roll Number' not in csv_reader.fieldnames:
            raise HTTPException(status_code=400, detail="CSV must contain 'Name' and 'Roll Number' columns.")

        added_count = 0
        for row in csv_reader:
            name = row['Name'].strip()
            roll_number = row['Roll Number'].strip()
            
            # Skip empty rows or duplicate roll numbers
            if not name or not roll_number:
                continue
            if roll_number in roster_map:
                continue
                
            student_record = {
                "Name": name,
                "Roll Number": roll_number,
                "Status": "Absent" # Default status on upload
            }
            
            # Add to both Array and Hash Map
            roster_list.append(student_record)
            roster_map[roll_number] = student_record
            added_count += 1
            
        return {"message": f"Successfully parsed and added {added_count} students."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error parsing CSV file: {str(e)}")


@app.post("/add-walk-in", status_code=status.HTTP_201_CREATED)
async def add_walk_in(student: WalkInStudent):
    """
    Accepts a JSON payload to manually add a single student to both data structures.
    """
    # O(1) Check for duplicates
    if student.roll_number in roster_map:
        raise HTTPException(status_code=400, detail="Student with this Roll Number already exists.")
        
    student_record = {
        "Name": student.name,
        "Roll Number": student.roll_number,
        "Status": "Present" # Assuming walk-ins are physically present to register
    }
    
    # Add to both Array and Hash Map
    roster_list.append(student_record)
    roster_map[student.roll_number] = student_record
    
    return {"message": "Walk-in student added successfully.", "student": student_record}


@app.post("/check-in", status_code=status.HTTP_200_OK)
async def check_in(request: CheckInRequest):
    raw_data = request.roll_number
    roll_number = raw_data
    
    # Check for dynamic rotating QR code format
    if "|" in raw_data:
        parts = raw_data.split("|")
        if len(parts) == 2:
            roll_number = parts[0]
            try:
                qr_timestamp = float(parts[1])
                current_time = time.time()
                # Use a 10 second buffer to account for scanning/network latency
                if current_time - qr_timestamp > 10:
                    raise HTTPException(status_code=400, detail="QR Code expired. Please refresh your ticket.")
                if qr_timestamp - current_time > 5: # basic check for future time drift
                    raise HTTPException(status_code=400, detail="Invalid QR Code time.")
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid QR Code format.")

    # O(1) Lookup
    if roll_number not in roster_map:
        raise HTTPException(status_code=404, detail="Student not found in roster.")
    
    student = roster_map[roll_number]
    if student["Status"] == "Present":
        return {"message": "Already checked in", "student": student}
        
    student["Status"] = "Present"
    return {"message": "Check-in successful", "student": student}


@app.get("/export-excel")
async def export_excel():
    """
    Uses pandas to convert the Array into an .xlsx file and returns it as a downloadable FileResponse.
    """
    if not roster_list:
        raise HTTPException(status_code=400, detail="Roster is empty. Nothing to export.")
        
    try:
        # Convert Array (list of dicts) into a pandas DataFrame
        df = pd.DataFrame(roster_list)
        
        # Save DataFrame to a temporary Excel file
        temp_dir = tempfile.gettempdir()
        temp_file_path = os.path.join(temp_dir, "hackathon_attendance_roster.xlsx")
        
        # openpyxl engine is required for .xlsx export
        df.to_excel(temp_file_path, index=False, engine='openpyxl')
        
        # Return as downloadable FileResponse
        return FileResponse(
            path=temp_file_path,
            filename="hackathon_attendance_roster.xlsx",
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error exporting to Excel: {str(e)}")


@app.get("/roster")
async def get_roster():
    """
    Returns the complete array of students and their current status.
    """
    return roster_list


@app.get("/", response_class=HTMLResponse)
async def root():
    """Serves the isolated mobile scanner UI directly on the Ngrok root URL."""
    file_path = os.path.join(os.path.dirname(__file__), "scanner.html")
    with open(file_path, "r", encoding="utf-8") as file:
        return file.read()
