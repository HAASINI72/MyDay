from app import app
from flask import session

from services.task_service import (
    create_task,
    get_user_tasks,
    update_task,
    complete_task,
    delete_task,
    TaskNotFoundError,
)

with app.test_request_context("/"):
    # Simulate the authenticated user
    session["user_id"] = 1

    task_id = None

    try:
        print("\n--- TASK SERVICE TEST ---")

        # 1. Create a task
        task_id = create_task(
            title="Test MyDay AI Task",
            description="Testing task management with MySQL",
            priority="Medium",
            due_date="2026-12-10",
        )
        print("1. Task created successfully. ID:", task_id)

        # 2. List tasks
        tasks = get_user_tasks()
        task = next((t for t in tasks if t["id"] == task_id), None)

        assert task is not None
        print("2. Task retrieved successfully.")

        # 3. Update task
        update_task(
            task_id,
            title="Updated MyDay AI Task",
            priority="High",
        )
        print("3. Task updated successfully.")

        # 4. Mark task completed
        complete_task(task_id)

        tasks = get_user_tasks(status="Completed")
        task = next((t for t in tasks if t["id"] == task_id), None)

        assert task is not None
        print("4. Task marked as completed successfully.")

        # 5. Delete task
        delete_task(task_id)
        task_id = None
        print("5. Task deleted successfully.")

        print("\nALL TASK SERVICE TESTS PASSED!")

    finally:
        # Clean up if a test fails before deletion
        if task_id is not None:
            try:
                delete_task(task_id)
            except TaskNotFoundError:
                pass