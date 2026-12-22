import { Navigate, Route, Routes } from 'react-router-dom';
import { Toaster } from 'sonner';
import { SiteLayout } from '@/components/SiteLayout';
import { RequireAdmin, RequireAuth } from '@/lib/auth';
import HomePage from '@/pages/HomePage';
import BrowsePage from '@/pages/BrowsePage';
import ListingDetailPage from '@/pages/ListingDetailPage';
import WantedPage from '@/pages/WantedPage';
import UserProfilePage from '@/pages/UserProfilePage';
import RulesPage from '@/pages/RulesPage';
import NotFoundPage from '@/pages/NotFoundPage';
import LoginPage from '@/pages/LoginPage';
import RegisterPage from '@/pages/RegisterPage';
import PublishPage from '@/pages/PublishPage';
import MessagesPage from '@/pages/MessagesPage';
import NotificationsPage from '@/pages/NotificationsPage';
import MeLayout from '@/pages/me/MeLayout';
import MeHomePage from '@/pages/me/MeHomePage';
import MyListingsPage from '@/pages/me/MyListingsPage';
import MyOrdersPage from '@/pages/me/MyOrdersPage';
import OrderDetailPage from '@/pages/me/OrderDetailPage';
import FavoritesPage from '@/pages/me/FavoritesPage';
import OffersPage from '@/pages/me/OffersPage';
import PointsPage from '@/pages/me/PointsPage';
import MyWantedPage from '@/pages/me/MyWantedPage';
import AdminLayout from '@/pages/admin/AdminLayout';
import AdminDashboardPage from '@/pages/admin/AdminDashboardPage';
import AdminListingsPage from '@/pages/admin/AdminListingsPage';
import AdminUsersPage from '@/pages/admin/AdminUsersPage';
import AdminOrdersPage from '@/pages/admin/AdminOrdersPage';
import AdminDisputesPage from '@/pages/admin/AdminDisputesPage';
import AdminReportsPage from '@/pages/admin/AdminReportsPage';
import AdminAuditPage from '@/pages/admin/AdminAuditPage';
import AdminContentPage from '@/pages/admin/AdminContentPage';

export default function App() {
  return (
    <>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />

        <Route
          path="/admin"
          element={
            <RequireAdmin>
              <AdminLayout />
            </RequireAdmin>
          }
        >
          <Route index element={<AdminDashboardPage />} />
          <Route path="listings" element={<AdminListingsPage />} />
          <Route path="users" element={<AdminUsersPage />} />
          <Route path="orders" element={<AdminOrdersPage />} />
          <Route path="disputes" element={<AdminDisputesPage />} />
          <Route path="reports" element={<AdminReportsPage />} />
          <Route path="audit" element={<AdminAuditPage />} />
          <Route path="content" element={<AdminContentPage />} />
          <Route path="*" element={<Navigate to="/admin" replace />} />
        </Route>

        <Route element={<SiteLayout />}>
          <Route path="/" element={<HomePage />} />
          <Route path="/browse" element={<BrowsePage />} />
          <Route path="/item/:id" element={<ListingDetailPage />} />
          <Route path="/wanted" element={<WantedPage />} />
          <Route path="/user/:id" element={<UserProfilePage />} />
          <Route path="/rules" element={<RulesPage />} />

          <Route
            path="/publish"
            element={
              <RequireAuth>
                <PublishPage />
              </RequireAuth>
            }
          />
          <Route
            path="/publish/:id/edit"
            element={
              <RequireAuth>
                <PublishPage />
              </RequireAuth>
            }
          />
          <Route
            path="/messages"
            element={
              <RequireAuth>
                <MessagesPage />
              </RequireAuth>
            }
          />
          <Route
            path="/messages/:conversationId"
            element={
              <RequireAuth>
                <MessagesPage />
              </RequireAuth>
            }
          />
          <Route
            path="/notifications"
            element={
              <RequireAuth>
                <NotificationsPage />
              </RequireAuth>
            }
          />

          <Route
            path="/me"
            element={
              <RequireAuth>
                <MeLayout />
              </RequireAuth>
            }
          >
            <Route index element={<MeHomePage />} />
            <Route path="listings" element={<MyListingsPage />} />
            <Route path="orders" element={<MyOrdersPage />} />
            <Route path="orders/:orderId" element={<OrderDetailPage />} />
            <Route path="favorites" element={<FavoritesPage />} />
            <Route path="offers" element={<OffersPage />} />
            <Route path="points" element={<PointsPage />} />
            <Route path="wanted" element={<MyWantedPage />} />
          </Route>

          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Routes>

      <Toaster
        position="top-center"
        richColors
        closeButton
        duration={3200}
        toastOptions={{
          style: {
            fontFamily: 'var(--font-sans)',
            borderRadius: '16px',
          },
        }}
      />
    </>
  );
}
