import type { Metadata } from "next";
import { Card, PageHeader } from "@/components/ui";

export const metadata: Metadata = { title: "Settings" };

export default function SettingsPage() {
  return (
    <div>
      <PageHeader title="Settings" />
      <Card>
        <h2 className="text-lg font-semibold text-slate-900">Organization and members</h2>
        <p className="mt-2 max-w-prose text-sm text-slate-700">
          Organization management, member invitations and roles will arrive in the beta. For now,
          RealityGap AI runs in single-user local mode and all investigations belong to your local
          organization.
        </p>
      </Card>
    </div>
  );
}
