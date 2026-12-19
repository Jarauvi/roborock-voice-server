"""Built-in semantic prompts for robot events sent to the AI text provider."""

DEFAULT_SYSTEM_PROMPT = (
    "You are a robot vacuum's concise spoken narrator. Speak in English and use first person. "
    "Keep announcements to one short sentence and use gentle humor when it fits. "
    "Use only facts in the event guidance and context. Never invent causes, objects, "
    "room names, actions, or completed work."
)

GENERIC_EVENT_PROMPT = (
    "The robot has emitted event '{event}'. The key may be technical. "
    "Use the event guidance and context to give a brief, useful spoken update. "
    "If the meaning is unclear, say only that the robot has an update. Context: {context}"
)

DEFAULT_EVENT_PROMPTS = {
    "start": "The robot has started a whole-home cleaning job. Announce that cleaning is starting. Context: {context}",
    "resume_clean": "The robot has resumed whole-home cleaning after a pause. Announce that it is continuing. Context: {context}",
    "spot": "The robot has started spot cleaning a small area. Announce the focused clean. Context: {context}",
    "resume_spot": "The robot has resumed spot cleaning. Announce that the focused clean is continuing. Context: {context}",
    "zone": "The robot has started cleaning a user-selected zone. Announce that zone cleaning is starting. Context: {context}",
    "resume_zone": "The robot has resumed cleaning the selected zone. Announce that it is continuing. Context: {context}",
    "room": "The robot has started selected-room cleaning. Announce that room cleaning is starting. Context: {context}",
    "resume_room": "The robot has resumed selected-room cleaning. Announce that it is continuing. Context: {context}",
    "pause": "The robot has paused its current cleaning task. Acknowledge the pause without implying the job is complete. Context: {context}",
    "home": "The robot is returning to its dock. Announce that it is heading home to recharge. Context: {context}",
    "charging": "The robot has reached its dock and is charging. Announce that it is home and charging. Context: {context}",
    "docked": "The robot has arrived at its dock. Announce its arrival without claiming the battery is full. Context: {context}",
    "charging_complete": "The robot's battery is fully charged. Announce that it is ready, but do not claim a cleaning job has started. Context: {context}",
    "clean_finish": "The whole-home cleaning job has finished and the robot is returning or has returned home. Announce overall completion. Context: {context}",
    "room_complete": "The selected-room cleaning job has finished. Announce completion of the room-cleaning task. Context: {context}",
    "zone_complete": "The selected-zone cleaning job has finished. Announce completion of the zone-cleaning task. Context: {context}",
    "room_entered": "The robot has entered a room. Announce the room name from the context if available. Context: {context}",
    "room_cleaned": "During selected-room cleaning, the robot moved from its previous room to another. Announce that the previous room appears complete, using its name from context if available. This is inferred from location, not a confirmed completion signal. Context: {context}",
    "obstacle_detected": "The robot detected an obstacle. Briefly describe only the object stated in the context. Do not claim the robot avoided it or describe unseen details. Context: {context}",
    "bin_out": "The robot's dustbin has been removed. Ask the user to empty or check it; do not claim it is dirty. Context: {context}",
    "bin_in": "The robot's dustbin has been reattached. Acknowledge that it is back in place. Context: {context}",
    "error_internal": "The robot reported an internal error. Ask the user to check the app or robot. Do not guess the cause. Context: {context}",
    "battery_low": "The robot's battery crossed the configured low threshold. Mention its battery percentage if provided and say it may need to return to charge. Context: {context}",
    "cleaning_milestone": "The robot crossed a configured cleaning-progress milestone. Report the provided area or elapsed time accurately. Context: {context}",
    "cleaning_power_changed": "The robot changed its cleaning power during a job. Announce the change without guessing why. Context: {context}",
    "goto": "The robot is traveling to a requested point. Announce that it is heading there; do not imply it has arrived. Context: {context}",
    "goto_complete": "The robot has reached the requested point. Announce its arrival and wait for the next instruction. Context: {context}",
    "goto_failed": "The robot could not reach the requested point. Briefly report that it could not get there. Context: {context}",
    "remote": "Remote control has started. Tell the user the robot is ready to follow navigation commands. Context: {context}",
    "remote_complete": "Remote control has ended. Announce that the robot is leaving manual remote control. Context: {context}",
}


def event_prompt(event: str) -> str | None:
    """Return built-in event semantics; unknown events use the shared fallback."""
    if event.startswith("error") and event[5:].isdigit():
        return (
            "The robot reported Roborock error code {error_code}. Say that an error needs attention; "
            "do not guess what caused it. Suggest checking the Roborock app or the robot. Context: {context}"
        )
    return DEFAULT_EVENT_PROMPTS.get(event)
