class ReservationError(Exception):
    pass


class ReservationSessionNotFoundError(ReservationError):
    pass


class ReservationSessionUnavailableError(ReservationError):
    pass


class InvalidSeatsError(ReservationError):
    pass


class SeatsOccupiedError(ReservationError):
    pass


class SeatQuotaExceededError(ReservationError):
    pass
