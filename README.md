# ChatSphere — Real-Time Chat System (Computer Networks Project)

## Tech Stack
- Backend: Python, Flask, Flask-SocketIO (WebSocket protocol)
- Database: MySQL
- Frontend: HTML, CSS, JavaScript, Socket.IO client

## Setup
1. Install MySQL and run `schema.sql`:
   ```
   mysql -u root -p < schema.sql
   ```
2. Create a virtual environment and install dependencies:
   ```
   python -m venv venv
   venv\Scripts\activate   (Windows)  |  source venv/bin/activate (Linux/Mac)
   pip install -r requirements.txt
   ```
3. Copy `.env.example` to `.env` and fill in your MySQL credentials.
4. Run the app:
   ```
   python app.py
   ```
5. Open `http://localhost:5000` in two different browsers (or incognito windows) to simulate sender and receiver.

## How it works (for viva)
- Client connects to server via WebSocket (Socket.IO) after login — this is the persistent network connection between sender/receiver.
- Messages are emitted as `send_message` events, stored in MySQL, then relayed to the receiver's "room" (identified by username) in real time.
- REST endpoint `/api/messages/<id>` loads chat history from MySQL on conversation open.
- Presence (`online`/`offline`) is broadcast on socket connect/disconnect.

## Folder Structure
```
chatapp/
├── app.py
├── schema.sql
├── requirements.txt
├── .env.example
├── templates/
│   ├── login.html
│   ├── register.html
│   └── chat.html
└── static/
    ├── css/ (auth.css, chat.css)
    └── js/chat.js
```
