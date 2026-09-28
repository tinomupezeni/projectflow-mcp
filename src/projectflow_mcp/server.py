import os
import httpx
from mcp.server.fastmcp import FastMCP

# Create the MCP server
mcp = FastMCP("ProjectFlow")

def get_auth() -> tuple[dict, dict]:
    """Authenticates with the backend and returns (headers, user_info)."""
    api_base_url = os.environ.get("PROJECTFLOW_API_URL", "https://projectflow.thuthuka.tech/api")
    user_email = os.environ.get("PROJECTFLOW_EMAIL")
    user_password = os.environ.get("PROJECTFLOW_PASSWORD")

    if not user_email or not user_password:
        raise ValueError("PROJECTFLOW_EMAIL and PROJECTFLOW_PASSWORD environment variables are required.")

    response = httpx.post(f"{api_base_url}/auth/login/", json={
        "email": user_email, 
        "password": user_password
    })
    
    if response.status_code != 200:
        raise Exception(f"Failed to authenticate: {response.text}")
        
    data = response.json()
    token = data.get("access_token")
    user_info = data.get("user", {})
    
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }
    return headers, user_info

@mcp.tool()
def list_projects() -> str:
    """List all available projects to get their IDs."""
    try:
        api_base_url = os.environ.get("PROJECTFLOW_API_URL", "https://projectflow.thuthuka.tech/api")
        headers, _ = get_auth()
        res = httpx.get(f"{api_base_url}/projects/", headers=headers)
        res.raise_for_status()
        
        projects = res.json()
        if not projects:
            return "No projects found."
            
        return "Available Projects:\n" + "\n".join(
            f"- [{p.get('id')}] {p.get('name')}" for p in projects
        )
    except Exception as e:
        return f"Error fetching projects: {str(e)}"

@mcp.tool()
def list_my_tasks(project_id: str = None, status: str = None) -> str:
    """List tasks assigned specifically to you. Optionally filter by project_id or status."""
    try:
        api_base_url = os.environ.get("PROJECTFLOW_API_URL", "https://projectflow.thuthuka.tech/api")
        headers, user = get_auth()
        user_id = user.get("id")
        
        params = {}
        if project_id: params["project_id"] = project_id
        if status: params["status"] = status
            
        res = httpx.get(f"{api_base_url}/tasks/", headers=headers, params=params)
        res.raise_for_status()
        
        tasks = res.json()
        if not tasks:
            return "No tasks found."
            
        # Filter specifically for the logged-in user
        my_tasks = []
        for t in tasks:
            is_assignee = (t.get("assignee") == user_id) or (user_id in t.get("assignees", []))
            if is_assignee:
                my_tasks.append(t)
                
        if not my_tasks:
            return "You have no tasks assigned to you right now."
            
        output = "Your Assigned Tasks:\n"
        for t in my_tasks:
            output += f"- [{t.get('id')}] ({t.get('status')}) {t.get('title')} [Priority: {t.get('priority')}]\n"
        return output
    except Exception as e:
        return f"Error fetching tasks: {str(e)}"

@mcp.tool()
def get_task_details(task_id: str) -> str:
    """Get the full details of a specific task, including description and subtasks."""
    try:
        api_base_url = os.environ.get("PROJECTFLOW_API_URL", "https://projectflow.thuthuka.tech/api")
        headers, _ = get_auth()
        res = httpx.get(f"{api_base_url}/tasks/{task_id}/", headers=headers)
        res.raise_for_status()
        
        t = res.json()
        output = f"Task: {t.get('title')}\nID: {t.get('id')}\nStatus: {t.get('status')}\nPriority: {t.get('priority')}\n\n"
        output += f"Description:\n{t.get('description', 'No description provided.')}\n\n"
        
        subtasks = t.get('subtasks', [])
        if subtasks:
            output += "Subtasks:\n"
            for st in subtasks:
                output += f"- [{st.get('id')}] ({st.get('status')}) {st.get('title')}\n"
        return output
    except Exception as e:
        return f"Error fetching task details: {str(e)}"

@mcp.tool()
def update_task_status(task_id: str, status: str) -> str:
    """Update the status of a specific task. Valid statuses: TODO, IN_PROGRESS, DONE"""
    if status not in ['TODO', 'IN_PROGRESS', 'DONE']:
        return "Error: Status must be TODO, IN_PROGRESS, or DONE"

    try:
        api_base_url = os.environ.get("PROJECTFLOW_API_URL", "https://projectflow.thuthuka.tech/api")
        headers, _ = get_auth()
        res = httpx.patch(f"{api_base_url}/tasks/{task_id}/", headers=headers, json={"status": status})
        res.raise_for_status()
        return f"Successfully updated task {task_id} to {status}."
    except Exception as e:
        return f"Error updating task: {str(e)}"

@mcp.tool()
def create_task(title: str, project_id: str, description: str = "", priority: str = "MEDIUM") -> str:
    """Create a new task on the board."""
    try:
        api_base_url = os.environ.get("PROJECTFLOW_API_URL", "https://projectflow.thuthuka.tech/api")
        headers, user = get_auth()
        user_id = user.get("id")
        payload = {
            "title": title,
            "project": project_id,
            "description": description,
            "priority": priority,
            "assignees": [user_id]
        }
        res = httpx.post(f"{api_base_url}/tasks/", headers=headers, json=payload)
        res.raise_for_status()
        
        task_id = res.json().get("id")
        return f"Successfully created task! New Task ID: {task_id}"
    except httpx.HTTPStatusError as e:
        return f"Error creating task (user_id={user_id}): {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error creating task: {str(e)}"

@mcp.tool()
def assign_task(task_id: str, email: str) -> str:
    """Assign a task to a user by their email address (must be an approved,
    active member of the task's workspace)."""
    try:
        api_base_url = os.environ.get("PROJECTFLOW_API_URL", "https://projectflow.thuthuka.tech/api")
        headers, _ = get_auth()

        # /api/users/search/ matches on name OR email substring, restricted
        # to approved+active users - filter to an exact email match so a
        # partial address (or another user sharing part of it) can't
        # silently assign the wrong person.
        search_res = httpx.get(f"{api_base_url}/users/search/", headers=headers, params={"q": email})
        search_res.raise_for_status()
        candidates = search_res.json()
        if isinstance(candidates, dict):
            candidates = candidates.get("results", [])

        match = next((u for u in candidates if u.get("email", "").lower() == email.lower()), None)
        if not match:
            return (
                f"No approved, active user found with email '{email}'. "
                "They may not be a member of this task's workspace yet, "
                "or their account isn't approved."
            )

        patch_res = httpx.patch(
            f"{api_base_url}/tasks/{task_id}/",
            headers=headers,
            json={"assignees": [match.get("id")]},
        )
        patch_res.raise_for_status()
        return f"Successfully assigned task {task_id} to {match.get('name') or email}."
    except httpx.HTTPStatusError as e:
        return f"Error assigning task: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error assigning task: {str(e)}"

@mcp.tool()
def create_subtask(title: str, task_id: str, description: str = "") -> str:
    """Create a subtask under an existing task."""
    try:
        api_base_url = os.environ.get("PROJECTFLOW_API_URL", "https://projectflow.thuthuka.tech/api")
        headers, _ = get_auth()
        payload = {
            "title": title,
            "task": task_id,
            "description": description
        }
        res = httpx.post(f"{api_base_url}/subtasks/", headers=headers, json=payload)
        res.raise_for_status()
        
        subtask_id = res.json().get("id")
        return f"Successfully created subtask! New SubTask ID: {subtask_id}"
    except Exception as e:
        return f"Error creating subtask: {str(e)}"

def main():
    mcp.run(transport='stdio')

if __name__ == "__main__":
    main()
