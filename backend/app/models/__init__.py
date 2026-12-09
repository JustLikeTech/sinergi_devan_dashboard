"""Import every model so Base.metadata holds the whole BSD v0.4 schema."""

from app.models.accounts import (
                                 AuditLog,
                                 AuthCode,
                                 Consent,
                                 CookieConsent,
                                 FarmerGroup,
                                 FarmerGroupMember,
                                 Notification,
                                 TrustedDevice,
                                 User,
)
from app.models.analysis import HealthClass, HealthClassScheme, ModelVersion, NdviAnalysis
from app.models.fields import Field, SubPlot
from app.models.imagery import CameraProfile, Image, OrthoMosaic, UploadBatch
from app.models.settings import AppSetting

__all__ = [
    "AppSetting", "AuditLog", "AuthCode", "CameraProfile", "Consent", "CookieConsent",
    "FarmerGroup", "FarmerGroupMember", "Field", "HealthClass", "HealthClassScheme", "Image",
    "ModelVersion", "NdviAnalysis", "Notification", "OrthoMosaic", "SubPlot", "TrustedDevice",
    "UploadBatch", "User",
]
