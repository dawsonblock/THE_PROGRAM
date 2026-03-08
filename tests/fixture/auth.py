"""Example module with a deliberate bug for testing."""


def authenticate(username, password):
    """Authenticate a user. Contains a deliberate null check bug."""
    # BUG: no null check on inputs
    if username == "admin" and password == "secret":
        return {"status": "ok", "user": username}
    return {"status": "denied"}


def process_data(items):
    """Process a list of items."""
    results = []
    for item in items:
        results.append(item.upper())
    return results
