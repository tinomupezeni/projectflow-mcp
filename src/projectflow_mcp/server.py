import os
from typing import Optional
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

def get_api_base_url() -> str:
    return os.environ.get("PROJECTFLOW_API_URL", "https://projectflow.thuthuka.tech/api")

def find_user_by_email(api_base_url: str, headers: dict, email: str) -> Optional[dict]:
    """Resolve an exact email to an approved, active user via /users/search/.

    That endpoint matches on name OR email substring, so filter down to an
    exact (case-insensitive) email match - otherwise a partial address (or
    another user sharing part of it) could silently resolve to the wrong
    person.
    """
    search_res = httpx.get(f"{api_base_url}/users/search/", headers=headers, params={"q": email})
    search_res.raise_for_status()
    candidates = search_res.json()
    if isinstance(candidates, dict):
        candidates = candidates.get("results", [])
    return next((u for u in candidates if u.get("email", "").lower() == email.lower()), None)

@mcp.tool()
def list_workspaces() -> str:
    """List all workspaces you have access to, with their IDs and names.
    Useful for getting a workspace_id before creating a project or listing
    conversations."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        res = httpx.get(f"{api_base_url}/workspaces/", headers=headers)
        res.raise_for_status()

        workspaces = res.json()
        if isinstance(workspaces, dict):
            workspaces = workspaces.get("results", [])
        if not workspaces:
            return "No workspaces found."

        return "Available Workspaces:\n" + "\n".join(
            f"- [{w.get('id')}] {w.get('name')}" for w in workspaces
        )
    except httpx.HTTPStatusError as e:
        return f"Error fetching workspaces: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error fetching workspaces: {str(e)}"

@mcp.tool()
def create_project(
    name: str,
    workspace_id: str,
    description: str = "",
    status: str = "planning",
    owner_email: str = None,
) -> str:
    """Create a new project in a workspace (use list_workspaces to find
    workspace_id). Valid statuses: planning, in-progress, completed, on-hold.
    Optionally pass owner_email to assign an explicit project owner (must be
    an accepted member of the workspace; defaults to your own account)."""
    valid_statuses = ("planning", "in-progress", "completed", "on-hold")
    if status not in valid_statuses:
        return f"Error: status must be one of {', '.join(valid_statuses)}."

    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        payload = {
            "name": name,
            "workspace": workspace_id,
            "description": description,
            "status": status,
        }
        if owner_email:
            match = find_user_by_email(api_base_url, headers, owner_email)
            if not match:
                return f"No approved, active user found with email '{owner_email}'."
            payload["owner"] = match.get("id")

        res = httpx.post(f"{api_base_url}/projects/", headers=headers, json=payload)
        res.raise_for_status()
        p = res.json()
        return f"Successfully created project '{p.get('name')}'! New Project ID: {p.get('id')}"
    except httpx.HTTPStatusError as e:
        return f"Error creating project: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error creating project: {str(e)}"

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
def create_task(title: str, project_id: str, description: str = "", priority: str = "MEDIUM", feature_id: str = None) -> str:
    """Create a new task on the board. Pass feature_id to link it straight to
    a feature (see list_features / create_feature) so the feature's progress
    tracks this task."""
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
        if feature_id:
            payload["feature"] = feature_id
        res = httpx.post(f"{api_base_url}/tasks/", headers=headers, json=payload)
        res.raise_for_status()

        task_id = res.json().get("id")
        return f"Successfully created task! New Task ID: {task_id}"
    except httpx.HTTPStatusError as e:
        return f"Error creating task: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error creating task: {str(e)}"

@mcp.tool()
def link_task_to_feature(task_id: str, feature_id: str) -> str:
    """Link an existing task to a feature (or pass feature_id='' to unlink),
    so the feature's progress reflects this task's completion."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        res = httpx.patch(
            f"{api_base_url}/tasks/{task_id}/",
            headers=headers,
            json={"feature": feature_id or None},
        )
        res.raise_for_status()
        if feature_id:
            return f"Linked task {task_id} to feature {feature_id}."
        return f"Unlinked task {task_id} from its feature."
    except httpx.HTTPStatusError as e:
        return f"Error linking task to feature: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error linking task to feature: {str(e)}"

@mcp.tool()
def assign_task(task_id: str, email: str) -> str:
    """Assign a task to a user by their email address (must be an approved,
    active member of the task's workspace)."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()

        match = find_user_by_email(api_base_url, headers, email)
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

@mcp.tool()
def search_users(query: str) -> str:
    """Search for approved, active users by name or email substring. Useful
    for finding a person's exact email before assigning a task or mentioning
    them in a message."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        res = httpx.get(f"{api_base_url}/users/search/", headers=headers, params={"q": query})
        res.raise_for_status()

        candidates = res.json()
        if isinstance(candidates, dict):
            candidates = candidates.get("results", [])
        if not candidates:
            return "No matching users found."

        return "Matching Users:\n" + "\n".join(
            f"- {u.get('name')} <{u.get('email')}> [{u.get('id')}]" for u in candidates
        )
    except Exception as e:
        return f"Error searching users: {str(e)}"

@mcp.tool()
def global_search(query: str, workspace_id: str = None) -> str:
    """Search across workspaces, projects, and tasks you can access. Optionally
    scope to a single workspace_id."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        params = {"q": query}
        if workspace_id:
            params["workspace_id"] = workspace_id
        res = httpx.get(f"{api_base_url}/search/", headers=headers, params=params)
        res.raise_for_status()

        data = res.json()
        workspaces = data.get("workspaces", [])
        projects = data.get("projects", [])
        tasks = data.get("tasks", [])
        if not workspaces and not projects and not tasks:
            return "No results found."

        output = ""
        if workspaces:
            output += "Workspaces:\n" + "\n".join(f"- [{w.get('id')}] {w.get('name')}" for w in workspaces) + "\n"
        if projects:
            output += "Projects:\n" + "\n".join(f"- [{p.get('id')}] {p.get('name')}" for p in projects) + "\n"
        if tasks:
            output += "Tasks:\n" + "\n".join(f"- [{t.get('id')}] ({t.get('status')}) {t.get('title')}" for t in tasks) + "\n"
        return output
    except Exception as e:
        return f"Error searching: {str(e)}"

@mcp.tool()
def list_conversations(workspace_id: str = None) -> str:
    """List your chat conversations: direct messages and the project channels
    of every project you can see. Optionally filter by workspace_id."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        params = {}
        if workspace_id:
            params["workspace_id"] = workspace_id
        res = httpx.get(f"{api_base_url}/conversations/", headers=headers, params=params)
        res.raise_for_status()

        conversations = res.json()
        if isinstance(conversations, dict):
            conversations = conversations.get("results", [])
        if not conversations:
            return "No conversations found."

        output = "Conversations:\n"
        for c in conversations:
            label = c.get("project_name") if c.get("kind") == "project" else "Direct Message"
            last = c.get("last_message")
            preview = f" - last: \"{last.get('body')}\"" if last else ""
            output += f"- [{c.get('id')}] ({c.get('kind')}) {label}{preview}\n"
        return output
    except Exception as e:
        return f"Error listing conversations: {str(e)}"

@mcp.tool()
def get_project_channel(project_id: str) -> str:
    """Get (or create) the chat channel for a project, including its id for
    use with list_messages / post_message."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        res = httpx.get(f"{api_base_url}/conversations/for-project/", headers=headers, params={"project_id": project_id})
        res.raise_for_status()

        c = res.json()
        members = c.get("participants_detail", [])
        output = f"Project Channel: {c.get('project_name')}\nConversation ID: {c.get('id')}\n"
        if members:
            output += "Members:\n" + "\n".join(f"- {m.get('name')} <{m.get('email')}>" for m in members) + "\n"
        return output
    except Exception as e:
        return f"Error fetching project channel: {str(e)}"

@mcp.tool()
def start_direct_message(workspace_id: str, email: str) -> str:
    """Start (or resume) a direct-message conversation with a user in a
    workspace, identified by their exact email. Returns the conversation ID
    to use with list_messages / post_message."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()

        match = find_user_by_email(api_base_url, headers, email)
        if not match:
            return f"No approved, active user found with email '{email}'."

        res = httpx.post(
            f"{api_base_url}/conversations/start/",
            headers=headers,
            json={"workspace_id": workspace_id, "user_id": match.get("id")},
        )
        res.raise_for_status()
        c = res.json()
        return f"Direct message with {match.get('name') or email} ready. Conversation ID: {c.get('id')}"
    except httpx.HTTPStatusError as e:
        return f"Error starting conversation: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error starting conversation: {str(e)}"

@mcp.tool()
def list_messages(conversation_id: str = None, task_id: str = None) -> str:
    """List chat messages. Pass task_id to read a task's comments (they live
    in the task's project channel), or conversation_id for a channel/DM."""
    if not conversation_id and not task_id:
        return "Error: provide either conversation_id or task_id."
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        params = {}
        if conversation_id:
            params["conversation_id"] = conversation_id
        if task_id:
            params["task_id"] = task_id
        res = httpx.get(f"{api_base_url}/messages/", headers=headers, params=params)
        res.raise_for_status()

        messages = res.json()
        if isinstance(messages, dict):
            messages = messages.get("results", [])
        if not messages:
            return "No messages found."

        output = "Messages:\n"
        for m in messages:
            mentions = m.get("mentions_detail", [])
            mention_str = f" (mentions: {', '.join(u.get('name') for u in mentions)})" if mentions else ""
            refs = m.get("references_detail", [])
            ref_parts = []
            for r in refs:
                if r.get("restricted"):
                    ref_parts.append(r.get("label", "restricted reference"))
                else:
                    label = r.get("label") or r.get("type")
                    link = r.get("link")
                    ref_parts.append(f"{label}{' -> ' + link if link else ''}")
            ref_str = f" (references: {'; '.join(ref_parts)})" if ref_parts else ""
            output += f"- [{m.get('id')}] {m.get('sender_name')}: {m.get('body')}{mention_str}{ref_str} ({m.get('created_at')})\n"
        return output
    except Exception as e:
        return f"Error listing messages: {str(e)}"

@mcp.tool()
def post_message(body: str, conversation_id: str = None, task_id: str = None, mention_emails: list[str] = None) -> str:
    """Post a chat message. Pass task_id to comment on a task (lands in its
    project channel) or conversation_id to post to a channel/DM. Optionally
    @mention people by exact email - they must be able to see the
    conversation."""
    if not conversation_id and not task_id:
        return "Error: provide either conversation_id or task_id."
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()

        payload = {"body": body}
        if conversation_id:
            payload["conversation"] = conversation_id
        if task_id:
            payload["task"] = task_id

        if mention_emails:
            mention_ids = []
            for email in mention_emails:
                match = find_user_by_email(api_base_url, headers, email)
                if not match:
                    return f"No approved, active user found with email '{email}' to mention."
                mention_ids.append(match.get("id"))
            payload["mentions"] = mention_ids

        res = httpx.post(f"{api_base_url}/messages/", headers=headers, json=payload)
        res.raise_for_status()
        m = res.json()
        return f"Message posted. ID: {m.get('id')}"
    except httpx.HTTPStatusError as e:
        return f"Error posting message: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error posting message: {str(e)}"

@mcp.tool()
def search_chat_references(workspace_id: str, query: str) -> str:
    """Search for tasks/projects/the workspace to '#' reference in a chat
    message, within a given workspace."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        res = httpx.get(
            f"{api_base_url}/conversations/reference-search/",
            headers=headers,
            params={"workspace_id": workspace_id, "q": query},
        )
        res.raise_for_status()
        results = res.json()
        if not results:
            return "No matching references found."
        return "References:\n" + "\n".join(
            f"- [{r.get('type')}] {r.get('label', r.get('name', ''))} ({r.get('id')})" for r in results
        )
    except Exception as e:
        return f"Error searching references: {str(e)}"

@mcp.tool()
def list_notifications(unread_only: bool = False) -> str:
    """List your notifications (mentions, task assignments, due dates, etc.)."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        res = httpx.get(f"{api_base_url}/notifications/", headers=headers)
        res.raise_for_status()

        notifications = res.json()
        if isinstance(notifications, dict):
            notifications = notifications.get("results", [])
        if unread_only:
            notifications = [n for n in notifications if not n.get("is_read")]
        if not notifications:
            return "No notifications found."

        output = "Notifications:\n"
        for n in notifications:
            flag = "" if n.get("is_read") else " [UNREAD]"
            output += f"- [{n.get('id')}] ({n.get('type')}) {n.get('title')}: {n.get('message')}{flag}\n"
        return output
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404:
            return ("Notifications are not available: the ProjectFlow backend does not "
                    "expose a notifications endpoint yet (GET /api/notifications/ returns 404). "
                    "This is a backend gap, not a client-side error.")
        return f"Error listing notifications: {str(e)}"
    except Exception as e:
        return f"Error listing notifications: {str(e)}"

@mcp.tool()
def mark_notification_read(notification_id: str) -> str:
    """Mark a single notification as read."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        res = httpx.patch(f"{api_base_url}/notifications/{notification_id}/", headers=headers, json={"is_read": True})
        res.raise_for_status()
        return f"Notification {notification_id} marked as read."
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404:
            return ("Notifications are not available: the ProjectFlow backend does not "
                    "expose a notifications endpoint yet. This is a backend gap, not a "
                    "client-side error.")
        return f"Error updating notification: {str(e)}"
    except Exception as e:
        return f"Error updating notification: {str(e)}"

@mcp.tool()
def mark_all_notifications_read() -> str:
    """Mark all of your notifications as read."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        res = httpx.post(f"{api_base_url}/notifications/mark-all-read/", headers=headers)
        res.raise_for_status()
        return "All notifications marked as read."
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404:
            return ("Notifications are not available: the ProjectFlow backend does not "
                    "expose a notifications endpoint yet. This is a backend gap, not a "
                    "client-side error.")
        return f"Error updating notifications: {str(e)}"
    except Exception as e:
        return f"Error updating notifications: {str(e)}"

@mcp.tool()
def list_milestones(project_id: str) -> str:
    """List milestones for a project."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        res = httpx.get(f"{api_base_url}/milestones/", headers=headers, params={"project_id": project_id})
        res.raise_for_status()

        milestones = res.json()
        if isinstance(milestones, dict):
            milestones = milestones.get("results", [])
        if not milestones:
            return "No milestones found."

        output = "Milestones:\n"
        for m in milestones:
            due = f" (due {m.get('due_date')})" if m.get("due_date") else ""
            output += f"- [{m.get('id')}] {m.get('title')} - {m.get('status_display')}{due}\n"
        return output
    except Exception as e:
        return f"Error listing milestones: {str(e)}"

@mcp.tool()
def create_milestone(project_id: str, title: str, due_date: str = None, description: str = "") -> str:
    """Create a milestone on a project. due_date is an ISO date string
    (YYYY-MM-DD), optional."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        payload = {"project": project_id, "title": title, "description": description}
        if due_date:
            payload["due_date"] = due_date
        res = httpx.post(f"{api_base_url}/milestones/", headers=headers, json=payload)
        res.raise_for_status()
        return f"Successfully created milestone! New Milestone ID: {res.json().get('id')}"
    except httpx.HTTPStatusError as e:
        return f"Error creating milestone: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error creating milestone: {str(e)}"

@mcp.tool()
def list_features(project_id: str) -> str:
    """List a project's features in user-flow order, with status and
    task-linked progress (done/total). Use this to see what the system does
    and how much of it is built, or to find a feature_id for create_task /
    link_task_to_feature / update_feature_status."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        res = httpx.get(f"{api_base_url}/features/", headers=headers, params={"project_id": project_id})
        res.raise_for_status()

        features = res.json()
        if isinstance(features, dict):
            features = features.get("results", [])
        if not features:
            return "No features planned yet for this project."

        output = "Features (in user-flow order):\n"
        for f in features:
            indent = "  " if f.get("parent") else ""
            progress = f" - {f.get('completed_task_count', 0)}/{f.get('task_count', 0)} tasks done" if f.get("task_count") else " - no tasks linked"
            output += f"{indent}- [{f.get('id')}] {f.get('title')} ({f.get('status_display')}){progress}\n"
        return output
    except Exception as e:
        return f"Error listing features: {str(e)}"

@mcp.tool()
def create_feature(project_id: str, title: str, description: str = "", parent_id: str = None) -> str:
    """Add a feature to a project's catalogue: a capability the system has or
    will have, appended to the end of the user-flow order. Pass parent_id to
    nest it under another feature. Status starts as 'planned'; link tasks to
    it (create_task's feature_id, or link_task_to_feature) to track progress,
    and use update_feature_status to move it to in_progress/done."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()

        existing = httpx.get(f"{api_base_url}/features/", headers=headers, params={"project_id": project_id})
        existing.raise_for_status()
        current = existing.json()
        if isinstance(current, dict):
            current = current.get("results", [])

        payload = {"project": project_id, "title": title, "description": description, "order": len(current)}
        if parent_id:
            payload["parent"] = parent_id

        res = httpx.post(f"{api_base_url}/features/", headers=headers, json=payload)
        res.raise_for_status()
        return f"Successfully created feature! New Feature ID: {res.json().get('id')}"
    except httpx.HTTPStatusError as e:
        return f"Error creating feature: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error creating feature: {str(e)}"

@mcp.tool()
def update_feature_status(feature_id: str, status: str) -> str:
    """Update a feature's status. Valid statuses: planned, in_progress, done."""
    if status not in ("planned", "in_progress", "done"):
        return "Error: status must be one of planned, in_progress, done."
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        res = httpx.patch(f"{api_base_url}/features/{feature_id}/", headers=headers, json={"status": status})
        res.raise_for_status()
        return f"Successfully updated feature {feature_id} to {status}."
    except httpx.HTTPStatusError as e:
        return f"Error updating feature: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error updating feature: {str(e)}"

@mcp.tool()
def reorder_features(project_id: str, ordered_feature_ids: list[str]) -> str:
    """Set the user-flow order of a project's features. Pass every feature_id
    for the project in the desired order (see list_features)."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        res = httpx.post(
            f"{api_base_url}/features/reorder/",
            headers=headers,
            json={"project_id": project_id, "ordered_ids": ordered_feature_ids},
        )
        res.raise_for_status()
        return f"Successfully reordered {len(ordered_feature_ids)} feature(s)."
    except httpx.HTTPStatusError as e:
        return f"Error reordering features: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error reordering features: {str(e)}"

@mcp.tool()
def list_sprint_commitments(date: str = None, mine_only: bool = True) -> str:
    """List daily sprint commitments. Pass date as YYYY-MM-DD (omit for all
    dates visible to you). Set mine_only=False to see your team's commitments
    across projects you can access."""
    try:
        api_base_url = get_api_base_url()
        headers, user = get_auth()
        params = {}
        if date:
            params["date"] = date
        if mine_only and user.get("id"):
            params["user_id"] = user.get("id")

        res = httpx.get(f"{api_base_url}/sprints/sprint-commitments/", headers=headers, params=params)
        res.raise_for_status()

        items = res.json()
        if isinstance(items, dict):
            items = items.get("results", [])
        if not items:
            return "No sprint commitments found."

        output = "Sprint Commitments:\n"
        for c in items:
            witnesses = c.get("witnesses") or []
            witness_str = (
                " | Witnesses: " + ", ".join(f"{w.get('witness_email') or w.get('witness')} ({w.get('status')})" for w in witnesses)
                if witnesses
                else ""
            )
            output += (
                f"- [{c.get('id')}] ({c.get('status')}) {c.get('date')} — {c.get('task_title')}\n"
                f"  Outcome: {c.get('outcome')}\n"
                f"  Done definition: {c.get('done_definition')}{witness_str}\n"
            )
        return output
    except httpx.HTTPStatusError as e:
        return f"Error listing sprint commitments: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error listing sprint commitments: {str(e)}"

@mcp.tool()
def create_sprint_commitment(
    task_id: str,
    outcome: str,
    done_definition: str,
    witness_emails: list[str] = None,
) -> str:
    """Create a daily sprint commitment for today tied to an existing task.
    outcome must name a deliverable in at least 4 words (e.g. 'Ship CSV import
    endpoint with unit tests'). done_definition states what proves it is done.
    Optionally pass witness_emails to tag teammates as witnesses."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        payload = {
            "task": task_id,
            "outcome": outcome,
            "done_definition": done_definition,
        }
        res = httpx.post(f"{api_base_url}/sprints/sprint-commitments/", headers=headers, json=payload)
        res.raise_for_status()

        data = res.json()
        commitment_id = data.get("id")
        lines = [f"Successfully created sprint commitment! New Commitment ID: {commitment_id}"]

        warnings = data.get("warnings") or []
        for w in warnings:
            lines.append(f"Warning: {w}")

        if witness_emails:
            user_ids = []
            missing = []
            for email in witness_emails:
                match = find_user_by_email(api_base_url, headers, email)
                if match and match.get("id"):
                    user_ids.append(match["id"])
                else:
                    missing.append(email)
            if user_ids:
                w_res = httpx.post(
                    f"{api_base_url}/sprints/sprint-commitments/{commitment_id}/tag_witnesses/",
                    headers=headers,
                    json={"user_ids": user_ids},
                )
                w_res.raise_for_status()
                lines.append(f"Tagged {len(user_ids)} witness(es).")
            if missing:
                lines.append(f"Could not find active user(s) for witness email(s): {', '.join(missing)}")

        return "\n".join(lines)
    except httpx.HTTPStatusError as e:
        return f"Error creating sprint commitment: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error creating sprint commitment: {str(e)}"

@mcp.tool()
def close_sprint_commitment(
    commitment_id: str,
    status: str,
    reason_category: str = None,
    reason_text: str = "",
    next_step: str = "",
) -> str:
    """Close a sprint commitment. Valid statuses: DONE, PARTIAL, NOT_DONE,
    DROPPED. When status is not DONE, reason_category is required and must be
    one of: blocked, scope_grew, estimate_wrong, dependency, priority_changed,
    away."""
    valid_statuses = ("DONE", "PARTIAL", "NOT_DONE", "DROPPED")
    valid_reasons = ("blocked", "scope_grew", "estimate_wrong", "dependency", "priority_changed", "away")
    if status not in valid_statuses:
        return f"Error: status must be one of {', '.join(valid_statuses)}."
    if status != "DONE":
        if not reason_category or reason_category not in valid_reasons:
            return f"Error: reason_category is required when status is not DONE and must be one of {', '.join(valid_reasons)}."

    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        payload = {"status": status, "reason_text": reason_text, "next_step": next_step}
        if reason_category:
            payload["reason_category"] = reason_category

        res = httpx.post(
            f"{api_base_url}/sprints/sprint-commitments/{commitment_id}/close/",
            headers=headers,
            json=payload,
        )
        res.raise_for_status()
        return f"Closed sprint commitment {commitment_id} as {status}."
    except httpx.HTTPStatusError as e:
        return f"Error closing sprint commitment: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error closing sprint commitment: {str(e)}"

@mcp.tool()
def add_sprint_commitment_evidence(
    commitment_id: str,
    kind: str,
    url: str = None,
    text: str = "",
) -> str:
    """Attach proof of completion to a sprint commitment. kind must be one of:
    link, pr, note."""
    if kind not in ("link", "pr", "note"):
        return "Error: kind must be one of link, pr, note."
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        payload = {"kind": kind, "text": text}
        if url:
            payload["url"] = url
        res = httpx.post(
            f"{api_base_url}/sprints/sprint-commitments/{commitment_id}/add_evidence/",
            headers=headers,
            json=payload,
        )
        res.raise_for_status()
        return f"Added {kind} evidence to sprint commitment {commitment_id}."
    except httpx.HTTPStatusError as e:
        return f"Error adding evidence: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error adding evidence: {str(e)}"

@mcp.tool()
def tag_sprint_commitment_witnesses(commitment_id: str, emails: list[str]) -> str:
    """Tag one or more teammates (by exact email) as witnesses on a sprint
    commitment you own."""
    if not emails:
        return "Error: provide at least one email address."
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        user_ids = []
        missing = []
        for email in emails:
            match = find_user_by_email(api_base_url, headers, email)
            if match and match.get("id"):
                user_ids.append(match["id"])
            else:
                missing.append(email)
        if not user_ids:
            return f"No approved, active users found for: {', '.join(missing)}"

        res = httpx.post(
            f"{api_base_url}/sprints/sprint-commitments/{commitment_id}/tag_witnesses/",
            headers=headers,
            json={"user_ids": user_ids},
        )
        res.raise_for_status()
        msg = f"Tagged {len(user_ids)} witness(es) on sprint commitment {commitment_id}."
        if missing:
            msg += f" Could not find: {', '.join(missing)}"
        return msg
    except httpx.HTTPStatusError as e:
        return f"Error tagging witnesses: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error tagging witnesses: {str(e)}"

@mcp.tool()
def decide_sprint_witness(commitment_id: str, decision: str) -> str:
    """Confirm or dispute a sprint commitment you were tagged as a witness on.
    decision must be 'confirm' or 'dispute'."""
    if decision not in ("confirm", "dispute"):
        return "Error: decision must be 'confirm' or 'dispute'."
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        res = httpx.post(
            f"{api_base_url}/sprints/sprint-commitments/{commitment_id}/witness/{decision}/",
            headers=headers,
        )
        res.raise_for_status()
        return f"Recorded witness decision '{decision}' on sprint commitment {commitment_id}."
    except httpx.HTTPStatusError as e:
        return f"Error recording witness decision: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error recording witness decision: {str(e)}"

@mcp.tool()
def get_sprint_review(week: str = None) -> str:
    """Get the weekly sprint review rollup (Monday-Friday): per-person
    completion rates, carry-overs, failure reasons, witness status, and
    unclosed commitments. Pass week as YYYY-MM-DD (any day in the target week;
    defaults to the current week)."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        params = {"week": week} if week else {}
        res = httpx.get(f"{api_base_url}/sprints/sprint-review/", headers=headers, params=params)
        res.raise_for_status()

        data = res.json()
        lines = [f"Sprint Review ({data.get('week_start')} to {data.get('week_end')}):"]

        rates = data.get("completion_rates") or []
        if rates:
            lines.append("\nCompletion rates:")
            for r in rates:
                pct = int(round((r.get("rate") or 0) * 100))
                lines.append(f"- {r.get('name')}: {r.get('done')}/{r.get('total')} ({pct}%)")
        else:
            lines.append("\nNo commitments recorded for this week.")

        carry_overs = data.get("carry_overs") or []
        if carry_overs:
            lines.append(f"\nCarry-overs ({len(carry_overs)}):")
            for co in carry_overs:
                lines.append(f"- [{co.get('task_id')}] {co.get('task_title')} ({co.get('date')})")

        reasons = data.get("reasons") or {}
        if reasons:
            lines.append("\nReasons for incomplete/dropped:")
            for cat, entries in reasons.items():
                lines.append(f"- {cat}: {len(entries)}")

        unclosed = data.get("unclosed_commitment_ids") or []
        if unclosed:
            lines.append(f"\nUnclosed commitments: {len(unclosed)} ({', '.join(unclosed)})")

        return "\n".join(lines)
    except httpx.HTTPStatusError as e:
        return f"Error fetching sprint review: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error fetching sprint review: {str(e)}"

@mcp.tool()
def log_time_entry(task_id: str, hours: float, date: str = None, notes: str = "") -> str:
    """Log time spent on a task. date is an ISO date string (YYYY-MM-DD),
    defaults to today on the server if omitted."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        payload = {"task": task_id, "hours": hours, "notes": notes}
        if date:
            payload["date"] = date
        res = httpx.post(f"{api_base_url}/time-entries/", headers=headers, json=payload)
        res.raise_for_status()
        return f"Successfully logged {hours}h. New Time Entry ID: {res.json().get('id')}"
    except httpx.HTTPStatusError as e:
        return f"Error logging time: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error logging time: {str(e)}"

@mcp.tool()
def list_time_entries(task_id: str = None, workspace_id: str = None) -> str:
    """List logged time entries, optionally filtered by task_id or workspace_id."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        params = {}
        if task_id:
            params["task_id"] = task_id
        if workspace_id:
            params["workspace_id"] = workspace_id
        res = httpx.get(f"{api_base_url}/time-entries/", headers=headers, params=params)
        res.raise_for_status()

        entries = res.json()
        if isinstance(entries, dict):
            entries = entries.get("results", [])
        if not entries:
            return "No time entries found."

        output = "Time Entries:\n"
        for e in entries:
            output += f"- [{e.get('id')}] {e.get('hours')}h by {e.get('user_name')} on {e.get('task_title')} ({e.get('date')}) {e.get('notes') or ''}\n"
        return output
    except Exception as e:
        return f"Error listing time entries: {str(e)}"

@mcp.tool()
def send_task_reminder(task_id: str) -> str:
    """Send a reminder notification to a task's assignee(s). Requires you to
    be a workspace manager, admin, or the workspace owner."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        res = httpx.post(f"{api_base_url}/tasks/{task_id}/send-reminder/", headers=headers)
        res.raise_for_status()
        return f"Reminder sent for task {task_id}."
    except httpx.HTTPStatusError as e:
        return f"Error sending reminder: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error sending reminder: {str(e)}"

@mcp.tool()
def remind_overdue_tasks(project_id: str) -> str:
    """Send reminders for all overdue tasks in a project. Requires you to be
    a workspace manager, admin, or the workspace owner."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()
        res = httpx.post(f"{api_base_url}/tasks/remind-overdue/", headers=headers, json={"project_id": project_id})
        res.raise_for_status()
        return f"Overdue task reminders sent for project {project_id}."
    except httpx.HTTPStatusError as e:
        return f"Error sending overdue reminders: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error sending overdue reminders: {str(e)}"

@mcp.tool()
def add_project_member(project_id: str, email: str) -> str:
    """Add a user (by exact email) to a project. They must already be an
    accepted member of the project's workspace. Requires you to be a
    workspace manager."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()

        match = find_user_by_email(api_base_url, headers, email)
        if not match:
            return f"No approved, active user found with email '{email}'."

        res = httpx.post(f"{api_base_url}/projects/{project_id}/members/", headers=headers, json={"user_id": match.get("id")})
        res.raise_for_status()
        return f"Successfully added {match.get('name') or email} to project {project_id}."
    except httpx.HTTPStatusError as e:
        return f"Error adding project member: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error adding project member: {str(e)}"

@mcp.tool()
def remove_project_member(project_id: str, email: str) -> str:
    """Remove a user (by exact email) from a project. Requires you to be a
    workspace manager."""
    try:
        api_base_url = get_api_base_url()
        headers, _ = get_auth()

        match = find_user_by_email(api_base_url, headers, email)
        if not match:
            return f"No approved, active user found with email '{email}'."

        res = httpx.delete(f"{api_base_url}/projects/{project_id}/members/{match.get('id')}/", headers=headers)
        res.raise_for_status()
        return f"Successfully removed {match.get('name') or email} from project {project_id}."
    except httpx.HTTPStatusError as e:
        return f"Error removing project member: {e.response.status_code} - {e.response.text}"
    except Exception as e:
        return f"Error removing project member: {str(e)}"

def main():
    mcp.run(transport='stdio')

if __name__ == "__main__":
    main()
