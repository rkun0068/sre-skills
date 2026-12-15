# Rules for picking and sending upstream kernel fixes

## Dedup against lore before picking and before posting

Search https://lore.kernel.org/all/ for the function name, file, syzbot
extid and bug title. Also check linux-next and the subsystem tree.

Drop the bug if any of these exist:

- a posted or pending patch for the same bug
- a maintainer reply saying it is a known issue
- a larger series that reworks the code (for example, replacing the lock),
  which makes a point fix unwanted

Run this check twice: when you pick the bug, and again right before
`git send-email`.
