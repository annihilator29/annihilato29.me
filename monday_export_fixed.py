import os, sys, getpass, requests, pandas as pd

MONDAY_API_URL = "https://api.monday.com/v2"

def api_request(token, query, variables=None, retries=3):
    headers = {"Authorization": token, "Content-Type": "application/json"}
    for attempt in range(retries):
        resp = requests.post(MONDAY_API_URL, headers=headers, json={"query":query,"variables":variables or {}})
        try:
            data = resp.json()
        except Exception:
            data = {"error": "non-json"}
        if resp.status_code == 429 or "Rate limit" in str(data):
            import time
            wait = 2 ** attempt
            print(f"⏳ Rate limit hit, retrying in {wait}s...")
            time.sleep(wait)
        elif resp.status_code == 200 and "errors" not in data:
            return data["data"]
        else:
            print(f"Error: {data}")
            raise RuntimeError(data)

def fetch_board_info(token, board_names):
    print("Fetching available boards...")
    query = "query { boards { id name } }"
    data = api_request(token, query)
    
    # Create a case-insensitive mapping
    boards_by_name = {}
    for b in data['boards']:
        # Store both original name and normalized name for lookup
        normalized_name = b['name'].strip().lower()
        boards_by_name[normalized_name] = {'id': b['id'], 'original_name': b['name']}
    
    # Debug: Print all available boards
    print("\n📋 Available boards:")
    for i, board in enumerate(data['boards'], 1):
        print(f"  {i}. '{board['name']}' (ID: {board['id']})")
    
    result = {}
    for name in board_names:
        normalized_name = name.strip().lower()
        if normalized_name in boards_by_name:
            board_info = boards_by_name[normalized_name]
            print(f"✅ Found board: '{board_info['original_name']}' (matched '{name}')")
            result[name] = board_info['id']  # Use original input name as key
        else:
            print(f"❌ Board not found: '{name}'")
            # Try to find similar names
            similar_boards = [b['original_name'] for b in boards_by_name.values() 
                            if name.lower() in b['original_name'].lower() or b['original_name'].lower() in name.lower()]
            if similar_boards:
                print(f"   💡 Similar boards found: {', '.join(similar_boards)}")
    
    if not result:
        sys.exit("No valid boards found.")
    return result

def fetch_items_for_board(token, board_id, columns):
    # Get column id and type for each user-requested column (by title)
    col_query = '''
    query($boardId: [ID!]) {
      boards(ids: $boardId) {
        columns { id title type }
      }
    }
    '''
    col_data = api_request(token, col_query, {"boardId": board_id})
    all_columns = col_data["boards"][0]["columns"]
    col_title_to_idtype = {c["title"].strip().lower(): (c["id"], c["type"]) for c in all_columns}
    col_ids_to_fetch = []
    for col in columns:
        k = col.strip().lower()
        if k not in col_title_to_idtype:
            print(f"⚠️ Column not found on board: {col}")
        else:
            col_ids_to_fetch.append((col_title_to_idtype[k][0], col))  # (column_id, column_title)

    if not col_ids_to_fetch:
        print("No valid columns to fetch.")
        return []

    # Now fetch all items with column values (paginated)
    results = []
    cursor = None
    while True:
        items_query = '''
        query($boardId: [ID!], $limit: Int!, $cursor: String) {
          boards(ids: $boardId) {
            items_page(limit: $limit, cursor: $cursor) {
              items {
                id
                name
                column_values { id text }
              }
              cursor
            }
          }
        }
        '''
        variables = {"boardId": board_id, "limit": 500, "cursor": cursor}
        data = api_request(token, items_query, variables)
        items = data["boards"][0]["items_page"]["items"]
        for item in items:
            row = {"Item Name": item["name"]}
            # Map requested columns
            colvalmap = {cv["id"]: cv["text"] for cv in item["column_values"]}
            for col_id, col_title in col_ids_to_fetch:
                row[col_title] = colvalmap.get(col_id, "")
            results.append(row)
        cursor = data["boards"][0]["items_page"]["cursor"]
        if not cursor:
            break
    return results

def main():
    # Prompt for API token if not set
    token = input("Enter Monday.com API token : ").strip()

    # Prompt for board names
    boards = input("Enter board names (comma-separated): ").split(",")
    boards = [b.strip() for b in boards if b.strip()]

    # Prompt for columns
    columns = input("Enter column names to fetch/export (comma-separated, case and spelling EXACT): ").split(",")
    columns = [c.strip() for c in columns if c.strip()]
    if not columns:
        sys.exit("No columns given.")

    board_ids = fetch_board_info(token, boards)
    export_rows = []
    for board_name, board_id in board_ids.items():
        print(f"\n📥 Exporting data from board '{board_name}'...")
        items = fetch_items_for_board(token, board_id, columns)
        for row in items:
            row["Board Name"] = board_name
            # Ensure each requested col exists in row
            for c in columns:
                if c not in row: row[c] = ""
            export_rows.append(row)
        print(f"   {len(items)} items exported from '{board_name}'.")

    if not export_rows:
        print("No items fetched.")
        sys.exit(1)
    col_order = ["Board Name", "Item Name"] + columns
    df = pd.DataFrame(export_rows)
    df = df[col_order] if all(c in df.columns for c in col_order) else df
    df.to_csv("monday_board_export.csv", index=False)
    print(f"\n✅ Export completed! Data saved to 'monday_board_export.csv'.")

if __name__ == "__main__":
    main()