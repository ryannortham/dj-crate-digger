class CurationProviderFailure(RuntimeError):
    """A provider cohort failed before any live queue mutation."""

    def __init__(
        self,
        message: str,
        *,
        policy_version: str,
        cohort_id: int | None,
    ) -> None:
        super().__init__(message)
        self.policy_version = policy_version
        self.cohort_id = cohort_id
