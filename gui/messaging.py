from loguru import logger
from gui.state import APPState
from nicegui import ui
from gui.avatars import comic_chat_message

def post_user_message(state: APPState, message: str):
    """A GUI verb speaks through the conversation.  Send DIRECTLY — never by
    clicking the Send button: mid-turn that button is DISABLED and the DOM
    swallows the click, so the drop/chip's message would die silently in
    the input box.  send() itself queues mid-turn messages ('Queued — the
    moment this reply lands'), which is exactly the behavior a verb needs.

    NiceGUI runs SYNC handlers in a worker thread — asyncio.create_task
    there raises 'no running event loop' and the verb dies invisibly (the
    hung 'edit the description' bug).  The send is scheduled onto the app
    loop thread-safely, from wherever the verb was spoken."""
    import asyncio
    logger.debug(f"post_user_message: {message[:120]}")
    state.user_input.value = message
    from messaging import send

    async def _sent():
        # A NEW TASK HAS NO SLOT: NiceGUI parents UI per task, and send()
        # speaks UI (ticker, balloons, notifies) — enter the conversation
        # box's own slot so the verb's turn has a home ('the slot stack
        # for this task is empty' was the whole hang)
        with state.user_input.parent_slot:
            await send(state)

    def _confess(fut):
        # a fire-and-forget send must never die silently — the 'creating a
        # look hangs' bug was an exception vanishing into an unread Future
        try:
            exc = fut.exception()
        except (asyncio.CancelledError, Exception):
            return
        if exc:
            logger.opt(exception=exc).error("GUI verb send FAILED")
            try:
                ui.notify(f"That didn't take — {str(exc)[:160]}", type='negative')
            except Exception:
                pass
    try:
        asyncio.get_running_loop().create_task(_sent()) \
            .add_done_callback(_confess)
    except RuntimeError:
        from nicegui import core
        loop = getattr(core, 'loop', None)
        if loop is None:
            logger.error("post_user_message: no event loop — the message "
                         "stays in the input box; press Send")
            return
        asyncio.run_coroutine_threadsafe(_sent(), loop) \
            .add_done_callback(_confess)
    
def new_item_messager(state: APPState, caption: str, message: str, caption_size: int = 2):
    from gui.elements import caption_action, CrudButtonKind
    with ui.row().classes('w-full') as row:
        caption_action(caption, CrudButtonKind.CREATE,
                       lambda _: post_user_message(state, message), caption_size)
    # set the top and bottom margin to 0
    row.style('margin-top: 0; margin-bottom: 0;')
    return row
    


def attach_reference(state, e) -> None:
    """
    An image dropped into the conversation: file it as a reference on the
    object being worked on (nearest ancestor that accepts uploads), show it in
    the chat, and tell the coauthor about it.
    """
    import os
    from loguru import logger
    from nicegui import ui
    from gui.selection import selection_to_context
    from storage.filepath import UPLOAD_PATH_TEMPLATES

    if not (e.type or "").startswith("image/"):
        ui.notify("Only images can be attached.", type="warning")
        return

    target = None
    try:
        for cls, pk in reversed(selection_to_context(state.selection)):
            if cls.__name__ in UPLOAD_PATH_TEMPLATES:
                obj = state.storage.read_object(cls=cls, primary_key=pk)
                if obj is not None:
                    target = obj
                    break
    except Exception as ex:
        logger.debug(f"attach target resolution failed: {ex}")
    if target is None:
        ui.notify("Open a series (or something inside one) first, then attach the image.", type="warning")
        return

    locator = state.storage.upload_reference_image(obj=target, name=e.name, data=e.content, mime_type=e.type)
    kind = target.__class__.__name__.replace("Model", "").replace("Asset", "").lower()
    from gui.thread import thread_aside
    thread_aside(state, f"📎 attached a reference image to this {kind}", image=locator)
    post_user_message(state, f"I attached a reference image for this {kind}: {locator}.  Use it as a visual reference here.")
