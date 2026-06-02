import socket

def send_alert(message: str):
    """Send an alert string to the local alert_dispatcher."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect("/tmp/alert_dispatcher.sock")
    sock.sendall((message + "\n").encode())
    sock.close()

# In the detection script:
send_alert("Option skew anomaly on SPX 4500C vs 4600C")