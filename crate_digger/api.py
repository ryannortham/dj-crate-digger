from fastapi import FastAPI
from pydantic import BaseModel
from typing import Dict

# This file serves as a stub for the future REST API integration.
# The core logic has been decoupled into `crate_digger/workflow.py`
# so that it can be invoked asynchronously via endpoints here.

app = FastAPI(title="DJ Crate Digger API")

class DigRequest(BaseModel):
    dry_run: bool = False
    skip_extract: bool = False
    skip_curate: bool = False
    # Add other DigOptions fields here...

@app.post("/api/v1/dig")
async def start_dig(request: DigRequest) -> Dict[str, int]:
    \"\"\"
    Start the guided end-to-end crate digging workflow.
    In the future, this should spawn a background task and yield
    WorkflowObserver events via Server-Sent Events (SSE) or WebSockets.
    \"\"\"
    # Example placeholder:
    # pipeline = _pipeline(None)
    # runner = WorkflowRunner(config, pipeline, JsonEventObserver())
    # summary = runner.run_dig(DigOptions(**request.model_dump()))
    # return summary
    return {"status": "Not Implemented Yet"}
