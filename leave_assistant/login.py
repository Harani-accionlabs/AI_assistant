"""Run once (and again if your session expires): opens a browser to sign in as you."""
from auth import login

if __name__ == "__main__":
    print("Signed in as:", login())
