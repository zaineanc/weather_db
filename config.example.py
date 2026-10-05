"""
config.example.py - template for config.py (database connection settings).

1. Copy this file to config.py in the same folder:   copy config.example.py config.py
2. Open config.py and fill in USERNAME and PASSWORD with your credentials for
   the PowerbyChirality SQL Server database. If you don't have them, ask
   Laura, Jaco, Zaine or Parnian.

PowerbyChirality backs the Allied Energy PowerPage Report and its dashboards.

config.py is gitignored. Never commit it, and never paste the password
anywhere else (chat, logs, other files).

Needs "ODBC Driver 18 for SQL Server" installed, and the office network
(the Azure firewall only accepts connections from there).
"""

DRIVER   = "ODBC Driver 18 for SQL Server"
SERVER   = "powerbychirality.database.windows.net"
PORT     = 1433
DATABASE = "PowerbyChirality"
USERNAME = ""   # fill in
PASSWORD = ""   # fill in

CONN_STRING = (
    f"DRIVER={{{DRIVER}}};SERVER=tcp:{SERVER},{PORT};DATABASE={DATABASE};"
    f"UID={USERNAME};PWD={{{PASSWORD}}};"
    "Encrypt=yes;TrustServerCertificate=no;Connection Timeout=30;"
)
