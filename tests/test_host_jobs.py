"""The job object's own arguments, at E1.

The first native run failed every host test with
``TypeError('None is not a valid string in this context')``: ``CreateJobObject``
was called with ``None`` for the job's name, and pywin32's wrapper requires a
string before it reaches Win32 at all. Containment had been green at E1 because
the controller is stubbed there, and had never run against real pywin32.

So these tests pin the argument form that pywin32 actually accepts. They cannot
prove that a real job object contains a real child - that is the native test's
job, and it is in ``tests/test_host_native.py``.
"""

from __future__ import annotations

import pytest

from sovereign_twin.host.errors import HostUnavailable
from sovereign_twin.host.windows_jobs import PywinautoJobController


class FakeWin32Job:
    JobObjectExtendedLimitInformation = 9

    def __init__(self) -> None:
        self.seen: dict = {}

    def CreateJobObject(self, attributes, name):
        self.seen["attributes"] = attributes
        self.seen["name"] = name
        return "job-handle"

    def QueryInformationJobObject(self, job, kind):
        return {"BasicLimitInformation": {"LimitFlags": 0}}

    def SetInformationJobObject(self, job, kind, info):
        self.seen["limits"] = info


def test_the_job_object_is_created_unnamed_with_a_string_name():
    controller = PywinautoJobController()
    fake = FakeWin32Job()
    controller._require = lambda: fake          # noqa: SLF001 - the seam under test
    controller.create()
    assert fake.seen["name"] == "", "pywin32 needs a string; None raises before Win32"
    assert fake.seen["attributes"] is None, "no inheritable attributes"


def test_the_limit_flags_are_set_on_the_job():
    controller = PywinautoJobController()
    fake = FakeWin32Job()
    controller._require = lambda: fake          # noqa: SLF001
    controller.create()
    assert fake.seen["limits"]["BasicLimitInformation"]["LimitFlags"] == \
        PywinautoJobController.LIMIT_FLAGS


def test_a_refused_creation_is_a_host_error_with_its_reason():
    controller = PywinautoJobController()

    class Refusing(FakeWin32Job):
        def CreateJobObject(self, attributes, name):
            raise TypeError("None is not a valid string in this context")

    controller._require = lambda: Refusing()    # noqa: SLF001
    with pytest.raises(HostUnavailable) as excinfo:
        controller.create()
    assert "job object" in str(excinfo.value)
