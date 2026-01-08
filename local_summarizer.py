import os
import time
import datetime
import sys
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
# Suppress warnings
import warnings
warnings.filterwarnings("ignore")

from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
import google.generativeai as genai
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configure Google Gemini
api_key = os.getenv("GEMINI_API_KEY")
if not api_key:
    print("Warning: GEMINI_API_KEY not found in environment variables.")
    api_key = input("Please enter your Google Gemini API Key: ").strip()
    if not api_key:
        print("Error: API Key is required.")
        sys.exit(1)

genai.configure(api_key=api_key)

def get_operational_week(date_obj):
    """
    Calculates the operational week number.
    The week containing January 1st is always Week 1 of the new year.
    Weeks start on Sunday.
    """
    year = date_obj.year
    
    def get_first_sunday(y):
        jan1 = datetime.date(y, 1, 1)
        # weekday: Mon=0, Tue=1, Wed=2, Thu=3, Fri=4, Sat=5, Sun=6
        # To get the Sunday on or before Jan 1:
        # If Jan 1 is Sun(6), offset 0.
        # If Jan 1 is Mon(0), offset 1.
        # If Jan 1 is Thu(3), offset 4.
        offset = (jan1.weekday() + 1) % 7
        return jan1 - datetime.timedelta(days=offset)

    this_year_start = get_first_sunday(year)
    next_year_start = get_first_sunday(year + 1)
    
    if date_obj >= next_year_start:
        # It belongs to the next week-year
        delta = (date_obj - next_year_start).days
        return (delta // 7) + 1
    elif date_obj < this_year_start:
        # It belongs to the previous week-year
        return get_operational_week(datetime.date(year - 1, 12, 31))
    else:
        delta = (date_obj - this_year_start).days
        return (delta // 7) + 1

def setup_driver():
    print("Launching Chrome...")
    options = webdriver.ChromeOptions()
    
    # Use a persistent but fresh directory
    # Using absolute path avoids some relative path issues on Windows
    session_dir = os.path.join(os.getcwd(), "selenium_session_v3")
    options.add_argument(f"--user-data-dir={session_dir}")
    
    # Basic stability flags, removing the fixed port which causes conflicts
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    
    driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=options)
    return driver

def summarize_text(text, week_num, date_range_str=""):
    print("\nGenerating operational report with Gemini...")
    try:
        # Load the operational prompt
        try:
            with open('prompt_operational.txt', 'r', encoding='utf-8') as f:
                base_prompt = f.read()
        except FileNotFoundError:
            print("Warning: prompt_operational.txt not found. Using default.")
            base_prompt = "Summarize the following operational logs."

        # Add context about the specific week
        current_date = time.strftime("%d/%m/%Y")
        context = f"Current Date: {current_date}\nStrict Date Range for Report: {date_range_str}\n"
        
        # Format the base_prompt with the week_num if placeholder exists
        try:
            formatted_base_prompt = base_prompt.replace("{week_num}", str(week_num))
        except:
            formatted_base_prompt = base_prompt

        full_prompt = f"{formatted_base_prompt}\n\n{context}\n\nChat History (Raw Logs):\n{text}"
        
        # Final reinforcement to ensure instructions are followed
        reinforcement = "\nIMPORTANT: Strictly follow the mapping dictionary (e.g., ק. אגם -> ק. אג\"ם, כפכף -> ככ) and NEVER include real names of individuals. Use the provided template format exactly."
        
        full_prompt = f"{formatted_base_prompt}\n\n{context}\n\nChat History (Raw Logs):\n{text}\n{reinforcement}"
        
        model_name = 'gemini-2.0-flash'
        print(f"Using model: {model_name}")
        model = genai.GenerativeModel(model_name)
        response = model.generate_content(full_prompt)
        return response.text
    except Exception as e:
        print(f"Error creating summary: {e}")
        try:
            print("\n--- Available Models for your key ---")
            for m in genai.list_models():
                if 'generateContent' in m.supported_generation_methods:
                    print(m.name)
            print("-------------------------------------")
        except Exception as e2:
            print(f"Could not list models: {e2}")
        return f"Error creating summary: {e}"

def filter_messages(messages):
    """
    Filters out routine security logs but KEEPS proactive operations AND date headers.
    """
    start_time = time.time()
    relevant_messages = []
    
    # Positive Signal (Operational)
    keep_keywords = [
        "⚔️", 
        "שליפות", "שליפה", 
        "מעצר", 
        "אמל\"ח", "אמלח", 
        "שיחות אזהרה", "שיחת אזהרה", 
        "מבצע", 
        "עליות אגמיות",
        "חלוקת צווים",
        "מיפוי",
        "פטיש חם",
        "החרמת", "הוחרם",
        "✅", "❌", "✔️", "✖️" # Critical for counted lists
    ]
    
    # Negative Signal (Routine to ignore)
    exclude_keywords = [
        "הוקפץ", "הוקפצו", "הוזנק", "הוזנקו",
        "תצפיות", "תצפית",
        "טומהוק", 
        "התקרבות", 
        "זריקת אבנים", "זריקת חפץ", 
        "חריג", 
        "מסתננים", "מסתנן",
        "תאונה", "שריפה", "הפגנה", "חיכוך"
    ]

    import re
    # Regex for dates like 25/12, 1/1/2026, or Hebrew days
    date_pattern = re.compile(r'(\d{1,2}[./-]\d{1,2})|יום (ראשון|שני|שלישי|רביעי|חמישי|שישי|שבת)|אתמול|היום')
    
    # Check for the extracted metadata timestamp [HH:MM, DD/MM/YYYY]
    # We want to be sure we don't accidentally filter out a valid message just because it has a timestamp
    
    for msg in messages:
        # 1. Check if it's a known DATE HEADER or metadata-rich line
        # If it has the [...] timestamp, it's definitely a message we want to check for content.
        has_timestamp = "[" in msg and "]" in msg and ":" in msg # Crude check for [12:00, ...]

        # If it's a short "System Date" header that we extracted via text (without metadata)
        if len(msg) < 50 and not has_timestamp and date_pattern.search(msg):
             relevant_messages.append(f"--- [DATE HEADER] {msg} ---")
             continue

        # 2. Check Positive Keywords
        is_relevant = any(k in msg for k in keep_keywords)
        
        # 3. Check Negative Keywords (Routine stuff)
        is_excluded = any(k in msg for k in exclude_keywords)
        
        # LOGIC:
        if is_relevant:
            relevant_messages.append(msg)
            continue
            
        if is_excluded:
            continue
            
        # Middle ground: Keep long context if unsure
        # Now that we have timestamps, "msg" might be longer due to metadata.
        # Length 60 is safe for context, but...
        # NEW RULE: If it's HUGE (> 200 chars), it's probably a detailed report or list. KEEP IT.
        if len(msg) > 200:
             relevant_messages.append(msg)
             continue

        if len(msg) > 60: 
             relevant_messages.append(msg)
            
    return relevant_messages

def main():
    chat_name = "פנתר - מבצעים"
    print(f"Targeting chat: {chat_name}")
        
    # Calculate suggested week number based on the operational week being summarized
    # The week being summarized is usually the one ending on the most recent Sunday.
    today = datetime.date.today()
    days_to_subtract = (today.weekday() - 6) % 7
    op_end = today - datetime.timedelta(days=days_to_subtract)
    op_start = op_end - datetime.timedelta(days=7)
    
    suggested_week = get_operational_week(op_start)
    week_str = str(suggested_week).zfill(2)

    week_num = input("Enter the Operational Week Number: ").strip()
    if not week_num:
        week_num = week_str

    driver = setup_driver()
    try:
        driver.get("https://web.whatsapp.com")
        print("\nPlease scan the QR code if handling login...")
        print("Waiting for WhatsApp Web to load...")
        
        wait = WebDriverWait(driver, 60)
        search_box_xpath = '//div[@contenteditable="true"][@data-tab="3"]'
        
        try:
            search_box = wait.until(EC.presence_of_element_located((By.XPATH, search_box_xpath)))
        except:
            print("Timeout waiting for WhatsApp Web to load. Did you scan the QR code?")
            return

        print(f"Searching for '{chat_name}'...")
        search_box.clear()
        search_box.send_keys(chat_name)
        time.sleep(2) 
        search_box.send_keys(Keys.ENTER)
        
        print("Chat opened. Starting Incremental Scraping...")
        time.sleep(5)
        
        # INCREMENTAL SCRAPING LOGIC
        # WhatsApp Web virtualizes the list. We must scrape visible messages, scroll up, scrape again.
        # We use a Set to deduplicate messages.
        # Use a Dict to deduplicate messages by metadata (timestamp+sender)
        # This allows us to keep only the longest/fullest version if an edited or "Read more" message is encountered
        collected_dict = {} 
        
        from selenium.webdriver.common.action_chains import ActionChains
        actions = ActionChains(driver)

        # 1. Focus Main Panel (still good practice)
        try:
            main_panel = driver.find_element(By.ID, 'main')
            actions.move_to_element(main_panel).click().perform()
        except:
            pass
            
        # CALCULATE TARGET START DATE (Last Sunday)
        import re
        today = datetime.date.today()
        # Mon=0...Sun=6. 
        # Calculate days to subtract to get to last Sunday (start of op week)
        # If today is Monday(0), we want previous Sunday (-1 or -8?)
        # User defined: Sun 08:00 to Sun 08:00.
        # Let's aim to fetch up to 10 days back just to be safe.
        days_to_subtract = (today.weekday() - 6) % 7
        if days_to_subtract == 0: days_to_subtract = 7 # If today is Sunday, verify we get FULL week back
        
        op_end_date = today # Today is the end
        op_start_date = today - datetime.timedelta(days=days_to_subtract + 7) # Last Sunday + one week buffer
        
        print(f"Targeting history back to: {op_start_date.strftime('%d/%m/%Y')}")

        # SCROLL LOOP with DATE CHECK
        max_scrolls = 80 # Reduced from 150 to prevent excessive waiting if date detection fails
        scroll_count = 0
        
        print(f"Targeting history back to: {op_start_date.strftime('%d/%m/%Y')} (Max steps: {max_scrolls})")

        while scroll_count < max_scrolls:
            scroll_count += 1
            
            # A. Scrape & Check Dates
            try:
                rows = driver.find_elements(By.XPATH, '//div[@id="main"]//div[@role="row"]')
                
                # Check top-most visible message date
                if rows:
                    top_text = rows[0].text
                    try:
                         meta = rows[0].find_element(By.CSS_SELECTOR, 'div[data-pre-plain-text]').get_attribute("data-pre-plain-text")
                         if meta: top_text = meta 
                    except: pass
                    
                    # SMART STOP: If we went back far enough, stop.
                    # Regex for Date: matches 29/12, 01/01/2025, 29.12.23 etc.
                    date_match = re.search(r'(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})', top_text)
                    if date_match:
                        try:
                            g1, g2, g3 = map(int, date_match.groups())
                            y = g3
                            if y < 100: y += 2000
                            
                            # Heuristic: Try DD/MM first
                            msg_date = None
                            try:
                                msg_date = datetime.date(y, g2, g1) # Y, M, D
                            except ValueError:
                                # Start failed (e.g. Month=28), try swapping
                                pass
                                
                            if not msg_date:
                                try:
                                    msg_date = datetime.date(y, g1, g2) # Y, M, D (Swpped)
                                except ValueError:
                                    pass

                            # If we still have an ambiguous date (e.g. 1/5 - Jan 5 or May 1),
                            # keep it as is. If it parses to future (May 1 > Today Jan 5), 
                            # we might want to check the other way.
                            if msg_date and msg_date > today:
                                # If DD/MM yielded a future date, try MM/DD
                                try:
                                    alt_date = datetime.date(y, g1, g2)
                                    if alt_date <= today:
                                        msg_date = alt_date
                                except: pass
                            
                            if msg_date:
                                # Debug print occasionally to show we are "seeing" dates
                                if scroll_count % 5 == 0:
                                    print(f"   [Debug] Top msg date: {msg_date.strftime('%d/%m/%Y')}")

                                if msg_date < op_start_date:
                                    print(f"  Reached older date ({msg_date.strftime('%d/%m/%Y')}), stopping scan.")
                                    break
                        except:
                            pass
                
                # Capture messages from current view
                for row in rows:
                    try:
                        # 1. Extract Metadata (Timestamp + Sender)
                        metadata = ""
                        try:
                            meta_elem = row.find_element(By.CSS_SELECTOR, 'div[data-pre-plain-text]')
                            metadata = meta_elem.get_attribute("data-pre-plain-text") or ""
                        except:
                            pass
                        
                        if not metadata: continue

                        # 2. Aggressive Expand & Capture (The "Copy" method)
                        # We force expansion and then take textContent which is the most reliable
                        try:
                            # Force expansion with a retry loop
                            for _ in range(3):
                                # Check for the specific "Read more" span
                                btns = row.find_elements(By.XPATH, ".//span[@role='button'][contains(., 'קרא עוד') or contains(., 'Read more')]")
                                if not btns:
                                    # If no button, check if ellipsis exists in the last characters
                                    row_text = row.text
                                    if "…" not in row_text[-5:]:
                                        break # Not truncated
                                    # Try a fallback click on the row to expand
                                    driver.execute_script("arguments[0].click();", row)
                                else:
                                    # Found the button - scroll to it and click
                                    driver.execute_script("arguments[0].scrollIntoView({block: 'center', inline: 'nearest'});", btns[0])
                                    time.sleep(0.3)
                                    driver.execute_script("arguments[0].click();", btns[0])
                                
                                time.sleep(0.7) # Wait for text to populate

                            # Now capture the full content like a "Copy" operation
                            msg_body = row.find_element(By.CSS_SELECTOR, ".copyable-text.selectable-text")
                            text = driver.execute_script("return arguments[0].textContent;", msg_body)
                        except:
                            # Fallback if specific selectors fail
                            text = row.text

                        # 3. Cleanup
                        if text:
                            text = text.replace("קרא עוד", "").replace("Read more", "").strip()

                        # 4. Store only the longest version (metadata is unique per message)
                        if metadata and text:
                            full_msg = f"{metadata}{text}"
                            if metadata not in collected_dict or len(full_msg) > len(collected_dict[metadata]):
                                collected_dict[metadata] = full_msg
                                
                    except Exception:
                        continue
                
                if scroll_count % 10 == 0:
                    print(f"  Step {scroll_count}: Collected {len(collected_dict)} unique messages...")
                
                # B. SCROLL LOGIC
                if rows:
                    driver.execute_script("arguments[0].scrollIntoView(true);", rows[0])
                    time.sleep(0.5)
                else:
                    driver.find_element(By.ID, 'main').send_keys(Keys.PAGE_UP)
                
                time.sleep(1.2) # Wait for network
                
            except Exception as e:
                # print(f"Error during scroll loop: {e}") # Debugging
                pass
        
        # Convert the dictionary values (the longest version of each message) back to a list
        raw_text_list = list(collected_dict.values())
        
        if not raw_text_list:
            print("No messages found.")
            return

        # CALCULATE DATES FOR VERIFICATION
        # User defined week: Sunday 08:00 to Sunday 08:00
        try:
            today = datetime.date.today()
            
            # Find the most recent Sunday
            # Mon=0, Sun=6.
            # If today is Sunday (6), offset is 0.
            # If today is Mon (0), offset is 1.
            days_to_subtract = (today.weekday() - 6) % 7
            
            op_end = today - datetime.timedelta(days=days_to_subtract)
            op_start = op_end - datetime.timedelta(days=7)
            
            date_range_str = f"{op_start.strftime('%d/%m')} (08:00) - {op_end.strftime('%d/%m/%Y')} (08:00)"
            print(f"\n--- Verification for 'Week {week_num}' ---")
            print(f"Auto-Detected Date Range (Sun-Sun): {date_range_str}")
            print(f"(Based on today's date: {today.strftime('%d/%m/%Y')})")
        except Exception as e:
            date_range_str = "Unknown Range"
            print(f"\nDate Calc Note: {e}")

        # LOGGING RANGE
        print("\n--- Message Range Coverage ---")
        # Since we collected incrementally and prepended, the first item should be oldest
        if len(raw_text_list) > 0:
            print(f"Oldest captured: {raw_text_list[0][:100]}...")
            print(f"Newest captured: {raw_text_list[-1][:100]}...")
        print(f"Total unique messages scanned: {len(raw_text_list)}")
        print("------------------------------\n")

        # NEW: Filter the messages
        print(f"Filtering {len(raw_text_list)} raw messages...")
        filtered_text_list = filter_messages(raw_text_list)
        print(f"Kept {len(filtered_text_list)} relevant operational messages.")
        
        # Save DEBUG log
        with open("debug_filtered_log.txt", "w", encoding="utf-8") as f:
            f.write("--- KEPT MESSAGES ---\n")
            f.write("\n".join(filtered_text_list))
            f.write("\n\n--- DISCARDED (Sample) ---\n")
            discarded = [m for m in raw_text_list if m not in set(filtered_text_list)]
            f.write("\n".join(discarded[:50]))
        print("(Debug log saved to debug_filtered_log.txt)")

        full_text = "\n".join(filtered_text_list)
        
        if not filtered_text_list:
            print("No relevant operational messages found after filtering.")
            full_text = "No operational events reported this week."
            
        print("Sending to AI...")
        summary = summarize_text(full_text, week_num, date_range_str)
        
        print("\n" + "="*30)
        print("   OPERATIONAL SUMMARY   ")
        print("="*30)
        print(summary)
        print("="*30)

        filename = f"summary_week_{week_num}.txt"
        with open(filename, "w", encoding='utf-8') as f:
            f.write(summary)
        print(f"\nSummary saved to {filename}")

        input("\nPress Enter to close the browser...")

    except Exception as e:
        print(f"An error occurred: {e}")
    finally:
        driver.quit()

if __name__ == "__main__":
    main()
