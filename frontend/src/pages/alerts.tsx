import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  BellRingIcon,
  CheckCircle2Icon,
  MailIcon,
  MailWarningIcon,
  SendIcon,
  ShieldCheckIcon,
  Trash2Icon,
  UserPlusIcon,
} from "lucide-react"
import * as React from "react"
import { Link } from "react-router"
import { toast } from "sonner"

import { PageHeader } from "@/components/app-shell"
import { ErrorState, EmptyState } from "@/components/states"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { ApiError } from "@/lib/api"
import { useApi } from "@/lib/auth"
import { ANOMALY_TYPE_LABEL, fmtDate, fmtDateTime } from "@/lib/format"
import type { AdminAccount, AlertStatus } from "@/lib/types"

const EMAIL = /^[^@\s<>"',;]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}$/

function message(error: unknown) {
  return error instanceof ApiError ? error.message : "Request failed"
}

function CreateAdmin() {
  const api = useApi()
  const client = useQueryClient()
  const [name, setName] = React.useState("")
  const [email, setEmail] = React.useState("")
  const [receives, setReceives] = React.useState(true)
  const [touched, setTouched] = React.useState(false)
  const emailValid = EMAIL.test(email.trim())
  const create = useMutation({
    mutationFn: () =>
      api.createAdmin({
        name: name.trim(),
        email: email.trim(),
        receives_alerts: receives,
      }),
    onSuccess: (admin) => {
      toast.success(`Administrator ${admin.name} created`)
      setName("")
      setEmail("")
      setTouched(false)
      client.invalidateQueries({ queryKey: ["alert-status"] })
    },
  })
  const submit = (event: React.FormEvent) => {
    event.preventDefault()
    setTouched(true)
    if (name.trim() && emailValid) create.mutate()
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <UserPlusIcon className="size-4" />
          Add an administrator
        </CardTitle>
        <CardDescription>
          Administrators receive an email as soon as a critical anomaly is
          detected.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form className="flex flex-col gap-4" onSubmit={submit} noValidate>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="admin-name">Full name</Label>
              <Input
                id="admin-name"
                value={name}
                maxLength={120}
                autoComplete="name"
                placeholder="e.g. Amina Benali"
                aria-invalid={touched && !name.trim()}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="admin-email">Email address</Label>
              <Input
                id="admin-email"
                type="email"
                value={email}
                maxLength={320}
                autoComplete="email"
                placeholder="name@satim.dz"
                aria-invalid={touched && !emailValid}
                onChange={(e) => setEmail(e.target.value)}
              />
              {touched && !emailValid && (
                <span className="text-xs text-destructive">
                  Enter a valid email address
                </span>
              )}
            </div>
          </div>
          <label className="flex cursor-pointer items-center gap-2.5 text-sm">
            <Checkbox
              checked={receives}
              onCheckedChange={(v) => setReceives(Boolean(v))}
            />
            Send critical anomaly alerts to this address
          </label>
          {create.isError && (
            <p className="text-sm text-destructive" role="alert">
              {message(create.error)}
            </p>
          )}
          <div>
            <Button type="submit" disabled={create.isPending}>
              <UserPlusIcon data-icon="inline-start" />
              {create.isPending ? "Creating…" : "Create administrator"}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  )
}

function AdminRow({
  admin,
  mailReady,
}: {
  admin: AdminAccount
  mailReady: boolean
}) {
  const api = useApi()
  const client = useQueryClient()
  const refresh = () => client.invalidateQueries({ queryKey: ["alert-status"] })
  const toggle = useMutation({
    mutationFn: (value: boolean) =>
      api.updateAdmin(admin.id, { receives_alerts: value }),
    onSuccess: refresh,
    onError: (e) => toast.error(message(e)),
  })
  const test = useMutation({
    mutationFn: () => api.testAdminEmail(admin.id),
    onSuccess: (r) => toast.success(`Test email sent to ${r.email}`),
    onError: (e) => toast.error(message(e)),
  })
  const remove = useMutation({
    mutationFn: () => api.deleteAdmin(admin.id),
    onSuccess: () => {
      toast.success(`${admin.name} removed`)
      refresh()
    },
    onError: (e) => toast.error(message(e)),
  })
  return (
    <TableRow>
      <TableCell>
        <div className="flex flex-col">
          <span className="font-semibold">{admin.name}</span>
          <span className="text-sm text-muted-foreground">{admin.email}</span>
        </div>
      </TableCell>
      <TableCell>
        <label className="flex cursor-pointer items-center gap-2 text-sm">
          <Checkbox
            checked={admin.receives_alerts}
            disabled={toggle.isPending}
            onCheckedChange={(v) => toggle.mutate(Boolean(v))}
            aria-label={`Critical alerts for ${admin.name}`}
          />
          {admin.receives_alerts ? "On" : "Off"}
        </label>
      </TableCell>
      <TableCell className="text-sm text-muted-foreground">
        {fmtDate(admin.created_at)}
      </TableCell>
      <TableCell>
        <div className="flex justify-end gap-1.5">
          <Button
            variant="outline"
            size="sm"
            disabled={!mailReady || test.isPending}
            onClick={() => test.mutate()}
            title={
              mailReady
                ? "Send a test email"
                : "Email delivery is not configured"
            }
          >
            <SendIcon data-icon="inline-start" />
            {test.isPending ? "Sending…" : "Test email"}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            disabled={remove.isPending}
            onClick={() => {
              if (window.confirm(`Remove ${admin.name} (${admin.email})?`))
                remove.mutate()
            }}
            aria-label={`Remove ${admin.name}`}
          >
            <Trash2Icon />
          </Button>
        </div>
      </TableCell>
    </TableRow>
  )
}

function Admins({ status }: { status: AlertStatus }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ShieldCheckIcon className="size-4" />
          Administrators
        </CardTitle>
        <CardDescription>
          {status.admins.filter((a) => a.receives_alerts).length} of{" "}
          {status.admins.length} receive critical alerts
        </CardDescription>
      </CardHeader>
      <CardContent>
        {status.admins.length ? (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Administrator</TableHead>
                <TableHead>Alerts</TableHead>
                <TableHead>Added</TableHead>
                <TableHead className="text-right">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {status.admins.map((admin) => (
                <AdminRow
                  key={admin.id}
                  admin={admin}
                  mailReady={status.mail_configured}
                />
              ))}
            </TableBody>
          </Table>
        ) : (
          <EmptyState
            compact
            icon={UserPlusIcon}
            title="No administrator yet"
            description="Create the first administrator above so critical anomalies reach someone."
          />
        )}
      </CardContent>
    </Card>
  )
}

function Delivery({ status }: { status: AlertStatus }) {
  const ready = status.enabled && status.mail_configured
  const receiving = status.admins.some((a) => a.receives_alerts)
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <BellRingIcon className="size-4" />
          How alerts work
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        {!status.enabled ? (
          <Alert>
            <MailWarningIcon />
            <AlertTitle>Alerts are turned off</AlertTitle>
            <AlertDescription>
              Set ALERTS_ENABLED=true to send emails.
            </AlertDescription>
          </Alert>
        ) : !status.mail_configured ? (
          <Alert variant="destructive">
            <MailWarningIcon />
            <AlertTitle>Email delivery is not configured</AlertTitle>
            <AlertDescription>
              Set SMTP_HOST (and credentials) in the backend environment. Alerts
              wait until delivery works; none are lost.
            </AlertDescription>
          </Alert>
        ) : !receiving ? (
          <Alert>
            <MailWarningIcon />
            <AlertTitle>Nobody receives alerts yet</AlertTitle>
            <AlertDescription>
              Add an administrator with alerts turned on.
            </AlertDescription>
          </Alert>
        ) : (
          <Alert>
            <CheckCircle2Icon />
            <AlertTitle>Alerts are active</AlertTitle>
            <AlertDescription>Sent from {status.sender}</AlertDescription>
          </Alert>
        )}
        <ul className="flex flex-col gap-2 text-muted-foreground">
          <li>
            • Only <b className="text-foreground">critical</b> anomaly episodes
            trigger an email, not every anomaly.
          </li>
          <li>
            • Each episode is emailed once, even if it lasts several days or is
            re-detected.
          </li>
          <li>
            • Only episodes active in the last {status.lookback_days} day
            {status.lookback_days === 1 ? "" : "s"} are alerted, so old history
            is never emailed.
          </li>
          <li>• Failed deliveries are retried automatically.</li>
        </ul>
        {ready && (
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <MailIcon className="size-3.5" />
            Local Docker setup: emails land in Mailpit at{" "}
            <a
              href="http://127.0.0.1:8025"
              target="_blank"
              rel="noreferrer"
              className="font-medium text-primary hover:underline"
            >
              127.0.0.1:8025
            </a>
          </p>
        )}
      </CardContent>
    </Card>
  )
}

function RecentAlerts({ status }: { status: AlertStatus }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Recent alerts</CardTitle>
        <CardDescription>
          Critical anomalies emailed to administrators
        </CardDescription>
      </CardHeader>
      <CardContent>
        {status.recent.length ? (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Merchant</TableHead>
                <TableHead>Anomaly</TableHead>
                <TableHead>Period</TableHead>
                <TableHead>Delivery</TableHead>
                <TableHead>When</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {status.recent.map((n) => (
                <TableRow key={n.alert_key}>
                  <TableCell>
                    <Link
                      to={`/anomalies/${encodeURIComponent(n.episode_id)}`}
                      className="font-semibold hover:underline"
                    >
                      {n.merchant_id}
                    </Link>
                  </TableCell>
                  <TableCell>
                    {ANOMALY_TYPE_LABEL[n.anomaly_type] ?? n.anomaly_type}
                  </TableCell>
                  <TableCell className="text-sm">
                    {fmtDate(n.start_date)}
                    {n.end_date !== n.start_date && ` – ${fmtDate(n.end_date)}`}
                  </TableCell>
                  <TableCell>
                    {n.state === "sent" ? (
                      <Badge variant="secondary">Sent to {n.recipients}</Badge>
                    ) : (
                      <Badge variant="destructive" title={n.error ?? undefined}>
                        Failed · {n.attempts} attempt
                        {n.attempts === 1 ? "" : "s"}
                      </Badge>
                    )}
                  </TableCell>
                  <TableCell className="text-sm text-muted-foreground">
                    {fmtDateTime(n.sent_at ?? n.updated_at)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : (
          <EmptyState
            compact
            icon={BellRingIcon}
            title="No alerts sent yet"
            description="When the detection engine finds a critical anomaly, the email appears here."
          />
        )}
      </CardContent>
    </Card>
  )
}

export function AlertsPage() {
  const api = useApi()
  const status = useQuery({
    queryKey: ["alert-status"],
    queryFn: ({ signal }) => api.alertStatus(signal),
    refetchInterval: 30_000,
  })
  return (
    <>
      <PageHeader
        title="Alerts"
        description="Email administrators as soon as a critical anomaly needs to be handled"
      />
      {status.isPending ? (
        <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
          <Skeleton className="h-72 rounded-2xl xl:col-span-7" />
          <Skeleton className="h-72 rounded-2xl xl:col-span-5" />
        </div>
      ) : status.isError ? (
        <ErrorState error={status.error} onRetry={() => status.refetch()} />
      ) : (
        <>
          <section className="grid grid-cols-1 gap-5 xl:grid-cols-12">
            <div className="flex flex-col gap-5 xl:col-span-7">
              <CreateAdmin />
              <Admins status={status.data} />
            </div>
            <div className="xl:col-span-5">
              <Delivery status={status.data} />
            </div>
          </section>
          <RecentAlerts status={status.data} />
        </>
      )}
    </>
  )
}
