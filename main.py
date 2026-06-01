from fastapi import FastAPI, Request
from datetime import datetime, timedelta
import pandas as pd
import os
import httpx
from twilio.rest import Client
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

app = FastAPI()

VAPI_API_KEY = os.getenv("VAPI_API_KEY")
VAPI_ASSISTANT_ID = os.getenv("VAPI_ASSISTANT_ID")
VAPI_PHONE_NUMBER_ID = os.getenv("VAPI_PHONE_NUMBER_ID")

# Twilio credentials
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN")
TWILIO_WHATSAPP_FROM = os.getenv("TWILIO_WHATSAPP_FROM")

SCHOOLS_FILE = "schools.xlsx"
LEADS_FILE = "leads.xlsx"

# Initialize scheduler
scheduler = BackgroundScheduler()
scheduler.start()


def send_whatsapp_message(to_number, message):
    """Send WhatsApp message via Twilio"""
    try:
        client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
        
        # Format phone number for WhatsApp
        if not to_number.startswith("whatsapp:"):
            to_number = f"whatsapp:{to_number}"
        
        message = client.messages.create(
            from_=TWILIO_WHATSAPP_FROM,
            body=message,
            to=to_number
        )
        
        return {"success": True, "sid": message.sid}
    except Exception as e:
        return {"success": False, "error": str(e)}


def check_and_send_reminders():
    """Check for upcoming demos and send reminders"""
    try:
        if not os.path.exists(LEADS_FILE):
            return
        
        leads_df = pd.read_excel(LEADS_FILE)
        now = datetime.now()
        
        for _, row in leads_df.iterrows():
            demo_date = row.get("demo_date", "")
            demo_time = row.get("demo_time", "")
            phone = row.get("phone", "")
            school_name = row.get("school_name", "Unknown")
            
            # Skip if any required field is empty or NaN
            if pd.isna(demo_date) or pd.isna(demo_time) or pd.isna(phone):
                continue
            
            if not demo_date or not demo_time or not phone:
                continue
            
            try:
                # Parse demo datetime
                demo_datetime_str = f"{demo_date} {demo_time}"
                demo_datetime = datetime.strptime(demo_datetime_str, "%Y-%m-%d %H:%M")
                
                # Send reminder 30 minutes before
                reminder_time = demo_datetime - timedelta(minutes=30)
                time_diff = (reminder_time - now).total_seconds()
                
                # If reminder time is within next 5 minutes, send it
                if 0 <= time_diff <= 300:
                    message = f"""🔔 Reminder - Kriyo Demo in 30 Minutes

School: {school_name}
Time: {demo_time}

Our team will call you shortly for your scheduled 30-minute demo.

Please keep your phone handy!
- Team Kriyo"""
                    
                    result = send_whatsapp_message(phone, message)
                    print(f"Reminder sent to {school_name}: {result}")
                    
            except Exception as e:
                print(f"Error processing reminder for {school_name}: {str(e)}")
                
    except Exception as e:
        print(f"Error in check_and_send_reminders: {str(e)}")


# Schedule reminder check every 5 minutes
scheduler.add_job(check_and_send_reminders, 'interval', minutes=5)


def create_leads_file():
    if not os.path.exists(LEADS_FILE):
        df = pd.DataFrame(
            columns=[
                "timestamp",
                "school_name",
                "phone",
                "interest",
                "demo_date",
                "demo_time",
                "summary"
            ]
        )
        df.to_excel(LEADS_FILE, index=False)


create_leads_file()


@app.get("/")
async def health():
    return {"status": "welcome to the kriyo-AI"}


@app.post("/test-whatsapp")
async def test_whatsapp(request: Request):
    """Test WhatsApp message sending"""
    try:
        try:
            body = await request.json()
            phone = body.get("phone", "+919347421419")
        except:
            # Default phone if no body provided
            phone = "+919347421419"
        
        message = """✅ Demo Scheduled - Kriyo Preschools

School: Test School
Date: 2026-06-01
Time: 16:30

We'll call you at the scheduled time for a 30-minute demo of our ERM platform.

Thank you!
- Team Kriyo"""
        
        result = send_whatsapp_message(phone, message)
        return result
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/start-call")
async def start_call(request: Request):
    """
    Trigger a call to a phone number
    Body: {"phone": "9347421419"}
    """
    try:
        try:
            body = await request.json()
        except Exception as json_error:
            return {
                "success": False, 
                "error": f"Invalid JSON body: {str(json_error)}. Send POST with JSON body like: {{\"phone\": \"9347421419\"}}"
            }
        
        phone = body.get("phone")
        
        if not phone:
            return {"success": False, "error": "Phone number required in body"}
        
        # Add +91 if not present
        if not phone.startswith("+"):
            phone = f"+91{phone}"
        
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://api.vapi.ai/call/phone",
                headers={
                    "Authorization": f"Bearer {VAPI_API_KEY}",
                    "Content-Type": "application/json"
                },
                json={
                    "assistantId": VAPI_ASSISTANT_ID,
                    "phoneNumberId": VAPI_PHONE_NUMBER_ID,
                    "customer": {
                        "number": phone
                    }
                },
                timeout=30.0
            )
            
            print(f"Status: {response.status_code}")
            print(f"Response: {response.text}")
            
            if response.status_code in [200, 201]:
                try:
                    data = response.json()
                    return {
                        "success": True,
                        "call_id": data.get("id"),
                        "phone": phone,
                        "response": data
                    }
                except:
                    return {
                        "success": True,
                        "phone": phone,
                        "message": "Call initiated (empty response)"
                    }
            else:
                return {
                    "success": False,
                    "status_code": response.status_code,
                    "error": response.text
                }
                
    except Exception as e:
        return {"success": False, "error": f"Unexpected error: {str(e)}"}


@app.post("/start-calls-batch")
async def start_calls_batch():
    """
    Start calls to all schools in schools.xlsx
    """
    try:
        if not os.path.exists(SCHOOLS_FILE):
            return {"success": False, "error": "schools.xlsx not found"}
        
        schools_df = pd.read_excel(SCHOOLS_FILE)
        results = []
        
        async with httpx.AsyncClient() as client:
            for _, row in schools_df.iterrows():
                phone = str(row["phone"]).strip()
                school_name = row["school_name"]
                
                # Add +91 if not present
                if not phone.startswith("+"):
                    phone = f"+91{phone}"
                
                try:
                    response = await client.post(
                        "https://api.vapi.ai/call/phone",
                        headers={
                            "Authorization": f"Bearer {VAPI_API_KEY}",
                            "Content-Type": "application/json"
                        },
                        json={
                            "assistantId": VAPI_ASSISTANT_ID,
                            "phoneNumberId": VAPI_PHONE_NUMBER_ID,
                            "customer": {
                                "number": phone
                            }
                        },
                        timeout=30.0
                    )
                    
                    print(f"{school_name} - Status: {response.status_code}")
                    print(f"Response: {response.text}")
                    
                    if response.status_code in [200, 201]:
                        try:
                            data = response.json()
                            results.append({
                                "school": school_name,
                                "phone": phone,
                                "success": True,
                                "call_id": data.get("id")
                            })
                        except:
                            results.append({
                                "school": school_name,
                                "phone": phone,
                                "success": True,
                                "message": "Call initiated"
                            })
                    else:
                        results.append({
                            "school": school_name,
                            "phone": phone,
                            "success": False,
                            "status_code": response.status_code,
                            "error": response.text
                        })
                except Exception as e:
                    results.append({
                        "school": school_name,
                        "phone": phone,
                        "success": False,
                        "error": str(e)
                    })
        
        return {"results": results}
        
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/vapi-webhook")
async def vapi_webhook(request: Request):

    import json

    try:
        payload = await request.json()
    except Exception as e:
        return {"error": str(e)}

    # Log every event
    with open("vapi_events.log", "a", encoding="utf-8") as f:
        f.write(json.dumps(payload, indent=2))
        f.write("\n" + "=" * 100 + "\n")

    message = payload.get("message", {})
    message_type = message.get("type")

    print("EVENT TYPE:", message_type)

    # REQUIRED FOR VAPI TOOL CALLS
    if message_type == "tool-calls":

        tool_calls = message.get("toolCalls", [])

        results = []

        for tool_call in tool_calls:

            print("TOOL CALL RECEIVED")
            print(tool_call)
            
            # Extract tool call data
            function_name = tool_call.get("function", {}).get("name")
            arguments = tool_call.get("function", {}).get("arguments", {})
            
            # Handle schedule_demo_static tool
            if function_name == "schedule_demo_static":
                school_name = arguments.get("school_name", "Unknown")
                demo_date = arguments.get("demo_date", "")
                demo_time = arguments.get("demo_time", "")
                
                # Get phone number from call data
                phone = payload.get("call", {}).get("customer", {}).get("number", "")
                
                # Save to leads
                if phone:
                    leads_df = pd.read_excel(LEADS_FILE)
                    leads_df.loc[len(leads_df)] = [
                        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        school_name,
                        phone,
                        "Interested",
                        demo_date,
                        demo_time,
                        "Demo scheduled via call"
                    ]
                    leads_df.to_excel(LEADS_FILE, index=False)
                    
                    # Send WhatsApp confirmation
                    whatsapp_message = f"""✅ Demo Scheduled - Kriyo Preschools

School: {school_name}
Date: {demo_date}
Time: {demo_time}

We'll call you at the scheduled time for a 30-minute demo of our ERM platform.

Thank you!
- Team Kriyo"""
                    
                    whatsapp_result = send_whatsapp_message(phone, whatsapp_message)
                    print(f"WhatsApp sent: {whatsapp_result}")

            results.append(
                {
                    "toolCallId": tool_call.get("id"),
                    "result": {
                        "success": True,
                        "message": f"Demo scheduled for {arguments.get('demo_date')} at {arguments.get('demo_time')}"
                    }
                }
            )

        return {"results": results}
    
    # Handle end-of-call-report to save all call data
    if message_type == "end-of-call-report":
        print("END OF CALL - Saving data")
        
        try:
            call_data = payload.get("call", {})
            phone = call_data.get("customer", {}).get("number", "")
            ended_reason = call_data.get("endedReason", "")
            
            # Skip saving if customer didn't answer
            if ended_reason == "customer-did-not-answer":
                print(f"⚠ Call not answered: {phone}")
                return {"success": True, "message": "Call not answered - not saved"}
            
            # Look up school name from phone
            school_name = "Unknown"
            if phone and os.path.exists(SCHOOLS_FILE):
                schools_df = pd.read_excel(SCHOOLS_FILE)
                schools_df["phone"] = schools_df["phone"].astype(str).str.strip()
                phone_clean = phone.replace("+91", "").strip()
                match = schools_df[schools_df["phone"] == phone_clean]
                if not match.empty:
                    school_name = match.iloc[0]["school_name"]
            
            # Extract analysis data
            analysis = payload.get("analysis", {})
            summary = analysis.get("summary", "No summary available")
            
            # Try to extract structured data from analysis
            structured_data = analysis.get("structuredData", {})
            interest = structured_data.get("interest", "Unknown")
            demo_date = structured_data.get("demo_date", "")
            demo_time = structured_data.get("demo_time", "")
            
            # Save to leads with retry logic
            try:
                leads_df = pd.read_excel(LEADS_FILE)
                leads_df.loc[len(leads_df)] = [
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    school_name,
                    phone,
                    interest,
                    demo_date,
                    demo_time,
                    summary
                ]
                leads_df.to_excel(LEADS_FILE, index=False)
                print(f"✓ Saved lead: {school_name} - {phone}")
            except PermissionError:
                # File is open - save to backup
                backup_file = f"leads_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
                leads_df.to_excel(backup_file, index=False)
                print(f"⚠ leads.xlsx is open! Saved to {backup_file}")
        except Exception as e:
            print(f"Error saving lead: {str(e)}")

    return {"success": True}