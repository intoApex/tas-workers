"""Strategy Lab compatibility layer (2026-12-02). Loaded by Python before Freqtrade starts, on the spot Lab only.

Some frozen community strategy files call names that newer libraries removed: numpy.NAN and friends (numpy 2) and
fillna(method=...) (pandas 3). 15 strategies stopped with errors for that reason alone (Obelisk, ichi, the
CombinedBinHClucAndMAD and CombinedBinHAndClucV8XH variants). This puts those names back with their old meaning.
The strategy files are not touched: their SHA-256 stays what it was on the day they were added.
The leverage board and the AI league do not load this file: the league's bots run on Freqtrade 2026.10 exactly as written.
"""
try:
    import numpy as _np
    for _name, _value in (("NAN", _np.nan), ("NaN", _np.nan), ("Inf", _np.inf), ("PINF", _np.inf), ("NINF", -_np.inf)):
        if not hasattr(_np, _name):
            setattr(_np, _name, _value)
except Exception:
    pass

try:
    import pandas as _pd
    from pandas.core.generic import NDFrame as _NDFrame

    def _wrap(orig):
        def fillna(self, value=None, *args, method=None, **kwargs):
            if method is None:
                return orig(self, value, *args, **kwargs)
            fill = {"ffill": self.ffill, "pad": self.ffill, "bfill": self.bfill, "backfill": self.bfill}.get(method)
            if fill is None:
                return orig(self, value, *args, method=method, **kwargs)
            return fill(**{k: v for k, v in kwargs.items() if k in ("axis", "inplace", "limit")})
        fillna.__doc__ = orig.__doc__
        fillna._tas_compat = True
        return fillna

    for _cls in (_NDFrame, _pd.DataFrame, _pd.Series):
        if "fillna" in _cls.__dict__ and not getattr(_cls.__dict__["fillna"], "_tas_compat", False):
            setattr(_cls, "fillna", _wrap(_cls.__dict__["fillna"]))
except Exception:
    pass
