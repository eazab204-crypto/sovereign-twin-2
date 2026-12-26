-- Which process holds the desktop lease (T5-I, I6).
--
-- The lease has to survive a restart so that a second task cannot take a
-- desktop another task still believes it holds. That means the row also has to
-- remember which process wrote it: a row left by a process that is gone is an
-- orphan, and only recovery may release it.

ALTER TABLE host_desktop_lease ADD COLUMN owner_pid INTEGER;
