"""Parts of the App controller with their own state, one per area.

The App creates them and exposes them as attributes; pages call them there
(``app.devices.select(i)``, ``app.activity.records``, ...). Each service
takes the App for what is shared: emit()/post(), settings, the Tk root.
Like the App, they run on the Tk thread unless a method says otherwise.
"""
