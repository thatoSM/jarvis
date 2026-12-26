"""The model's way to the skills you taught with "watch me", for when you ask in other words."""
from .. import result as res
from .. import watchme


def pc_run_skill(name: str) -> str:
    """Run a job the user taught you by showing it ("watch me"). Use it whenever the request MEANS one of their skills, even in different words. Give the skill's saved name; give an empty name to list the skills and their steps.

    Args:
        name: The skill's saved name, or empty to list them.
    """
    if watchme.plain_name(name) not in watchme.load():
        skills = watchme.known()
        if not skills:
            return res.failed("The user has not taught any skill yet. They say 'watch me', do the job, then say 'done'.", "not_found")
        return res.ok(f"Their skills:\n{skills}\nCall pc_run_skill with one of these names only if it is what they meant.", "the skills file")
    return watchme.run(name)


pc_run_skill.give_up_seconds = 240  # a long job, yes/no questions included
