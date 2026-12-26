import React from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import { MembershipProvider } from './context/MembershipContext';
import { MembershipExperience } from './components/MembershipExperience';
import { Navbar, MobileNav } from './components/Layout';
import { Toaster } from './components/ui/sonner';
import { HomePage, AboutPage } from './pages/Home';
import { AccountDeletionPage, AdminAccountDeletionRequestsPage } from './pages/AccountDeletion';
import { PrivacyPage } from './pages/Privacy';
import { LoginPage, RegisterPage } from './pages/Auth';
import { ServicesPage } from './pages/Services';
import { CustomerDashboard, CustomerBookings } from './pages/Customer';
import { ProviderDashboard, ProviderServices, ProviderBookings } from './pages/Provider';
import { AdminDashboard, AdminProviders, AdminUsers, AdminBookings, AdminCategories } from './pages/Admin';
import './App.css';

const ProtectedRoute = ({ children, allowedRoles }) => {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="animate-spin w-12 h-12 border-4 border-violet-500 border-t-transparent rounded-full"></div>
      </div>
    );
  }

  if (!user) {
    return <Navigate to="/login" />;
  }

  if (allowedRoles && !allowedRoles.includes(user.role)) {
    return <Navigate to="/" />;
  }

  return children;
};

function AppContent() {
  const { loading }=useAuth();
  // Do not mount data-fetching screens before token restoration finishes.
  if(loading)return <div className="min-h-screen flex items-center justify-center" role="status" aria-label="Signing in"><div className="animate-spin w-12 h-12 border-4 border-violet-500 border-t-transparent rounded-full"/></div>;
  return (
    <div className="App dark">
      <Navbar />
      <Routes>
        <Route path="/" element={<HomePage />} />
        <Route path="/about" element={<AboutPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/services" element={<ServicesPage />} />
        <Route path="/privacy" element={<PrivacyPage />} />
        <Route path="/account-deletion" element={<AccountDeletionPage />} />
        <Route path="/admin/account-deletion" element={<ProtectedRoute allowedRoles={['admin']}><AdminAccountDeletionRequestsPage /></ProtectedRoute>} />
        
        <Route
          path="/customer/dashboard"
          element={
            <ProtectedRoute allowedRoles={['customer']}>
              <CustomerDashboard />
            </ProtectedRoute>
          }
        />
        <Route
          path="/customer/bookings"
          element={
            <ProtectedRoute allowedRoles={['customer']}>
              <CustomerBookings />
            </ProtectedRoute>
          }
        />

        <Route
          path="/provider/dashboard"
          element={
            <ProtectedRoute allowedRoles={['provider']}>
              <ProviderDashboard />
            </ProtectedRoute>
          }
        />
        <Route
          path="/provider/services"
          element={
            <ProtectedRoute allowedRoles={['provider']}>
              <ProviderServices />
            </ProtectedRoute>
          }
        />
        <Route
          path="/provider/bookings"
          element={
            <ProtectedRoute allowedRoles={['provider']}>
              <ProviderBookings />
            </ProtectedRoute>
          }
        />

        <Route
          path="/admin/dashboard"
          element={
            <ProtectedRoute allowedRoles={['admin']}>
              <AdminDashboard />
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/providers"
          element={
            <ProtectedRoute allowedRoles={['admin']}>
              <AdminProviders />
            </ProtectedRoute>
          }
        />
        <Route
          path="/admin/users"
          element={
            <ProtectedRoute allowedRoles={['admin']}>
              <AdminUsers />
            </ProtectedRoute>
          }
        />
        <Route path="/admin/bookings" element={<ProtectedRoute allowedRoles={['admin']}><AdminBookings /></ProtectedRoute>} />
        <Route path="/admin/categories" element={<ProtectedRoute allowedRoles={['admin']}><AdminCategories /></ProtectedRoute>} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      <MembershipExperience />
      <MobileNav />
      <Toaster position="top-right" richColors />
    </div>
  );
}

function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <MembershipProvider><AppContent /></MembershipProvider>
      </AuthProvider>
    </BrowserRouter>
  );
}

export default App;
