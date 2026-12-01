"""Console policy for the Windows SFX application."""


def configure_silent_children() -> None:
    import _winapi

    create_process = _winapi.CreateProcess
    if getattr(create_process, "__module__", None) == __name__:
        return

    def create_without_console(application, command, process_attrs, thread_attrs,
                               inherit, flags, env, cwd, startup):
        # subprocess and multiprocessing both use this entry point on Windows.
        # Keep caller-provided standard handles, including redirected IPC pipes.
        flags = (flags & ~(_winapi.CREATE_NEW_CONSOLE | 0x00000008)) | _winapi.CREATE_NO_WINDOW
        return create_process(application, command, process_attrs, thread_attrs,
                              inherit, flags, env, cwd, startup)

    _winapi.CreateProcess = create_without_console
