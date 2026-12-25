# Development and Xcode

Measure: `items dev`.

- **Regenerable**: one grouped proposal. Tell the lasting gain (abandoned tool, old projects) from the temporary gain: the cache of a tool used every day fills up again, and clearing it slows down the next install. Recommend keeping what brings nothing.
- **Simulators and runtimes**: ask which devices and iOS versions are still used. `runtime missing`: the simulator is unusable as is, a good candidate.
- **Device symbols**: useless if none of the user's iPhones or iPads runs that version any more; otherwise recreated at the next connection.
- **Xcode archives**: irreplaceable for reading crashes of a released version, and "no distribution recorded by Xcode" does not prove it was not released some other way. Ask which versions are still distributed, then propose the others.
- **Language runtimes** (Node, Python, Rust…): projects that target that version stop working. Ask.
- **Docker**: only the build cache is proposed. Images and volumes are sorted in Docker Desktop.
- **`node_modules`, `target`, `.venv`**: inside projects, so off limits. The user can delete them in dormant projects.
