from flask import Flask, request
from twilio.twiml.messaging_response import MessagingResponse
from twilio.rest import Client
import google.generativeai as genai

from dotenv import load_dotenv
import os

load_dotenv()
app = Flask(__name__)

# Configure Google Gemini API
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))

# Replace with your Twilio Account SID and Auth Token
account_sid = os.getenv("TWILIO_SID")
auth_token = os.getenv("TWILIO_TOKEN")

def get_last_n_messages(n, sender_phone_number):
    try:
        client = Client(account_sid, auth_token)
        # Verify if BOT_PHONE_NUMBER is set, otherwise might default to sandbox
        bot_number = os.getenv("BOT_PHONE_NUMBER")
        
        # When querying messages in a group/sandbox context, we trigger based on the 'to' number (our bot)
        # Note: In production WhatsApp API, reading history might be limited. 
        # This works for Twilio Sandbox where history is accessible for the session.
        all_messages = client.messages.list(
            to=bot_number,
            # We filter by the sender (the group or user) to summarize that specific conversation context
            from_=sender_phone_number,
            limit=50 # Fetch a reasonable batch to sort locally if needed
        )

        messages = sorted(all_messages, key=lambda msg: msg.date_sent, reverse=True)
        return messages[:n]
    except Exception as e:
        print(f"Error fetching messages: {e}")
        return []

def summarize_messages(messages): 
    if not messages:
        return "No messages found to summarize."

    # Reverse to have chronological order for the summary
    chat_history = "\n".join([f"- {msg.body}" for msg in reversed(messages)])

    try:
        with open('prompt.txt', 'r', encoding='utf-8') as f:
            base_prompt = f.read()
    except FileNotFoundError:
        base_prompt = "Please summarize the following WhatsApp group chat correspondence."

    full_prompt = f"{base_prompt}\n\nChat History:\n{chat_history}"

    try:
        # Use a model that supports text generation, e.g., 'gemini-pro'
        model = genai.GenerativeModel('gemini-1.5-flash')
        response = model.generate_content(full_prompt)
        return response.text
    except Exception as e:
        return f"Error creating summary with Gemini: {str(e)}"

@app.route('/bot', methods=['POST'])
def bot():
    print("CALLED BOT ROUTE")

    incoming_message = request.values.get('Body', '').strip().lower()
    sender_phone_number = request.values.get('From', '')
    
    # Check if the message comes from a WhatsApp group (usually format is whatsapp:+123456789)
    # Twilio groups often append info, but From is unique to the chat context.
    
    response = MessagingResponse()
    message = response.message()

    
    # Check for English or Hebrew commands
    # Normalized incoming_message is already lowercase and stripped
    is_summary_request = False
    command_prefix = ""
    
    prefixes = ['summarise', 'summarize', 'תסכם', 'סכם', 'תקציר']
    
    for prefix in prefixes:
        if incoming_message.startswith(prefix):
            is_summary_request = True
            command_prefix = prefix
            break

    if is_summary_request:
        try:
            # Split by the command prefix to handle spacing/arguments
            # This handles cases like "summarise 10" or "תסכם 10"
            parts = incoming_message.split(' ')
            
            # Simple heuristic: look for the first number in the parts
            n = 10 # Default
            for part in parts:
                if part.isdigit():
                    n = int(part)
                    break
            
            messages = get_last_n_messages(n, sender_phone_number)
            summary = summarize_messages(messages)

            print("--- Summary generated ---")
            print(summary)

            message.body(summary)

        except Exception as e:
            message.body(f'שגיאה: {str(e)}')
    else:
        # Default response / Help message
        help_text = (
            'היי! אני הבוט המסכם שלך. 🤖\n'
            'כדי לקבל סיכום של ההודעות האחרונות, שלח:\n'
            '*"תסכם 10"* (או כל מספר אחר)\n\n'
            'Hi! I\'m your Catch-up Companion.\n'
            'To summarize the last messages, send:\n'
            '*"summarise 10"*'
        )
        message.body(help_text)

    return str(response)

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5001, debug=True)