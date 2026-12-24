# Review rules

Report only problems that could cause wrong behavior, lost data, a security hole or a failing deploy. At most five small notes.

Look closest at: database migrations, transactions and locks, retries and duplicate messages, login and permissions, secrets, and anything that cannot be undone.

For each problem give the file and line, the exact situation that breaks, and what happens then.
Check that new tests would fail without the change.
