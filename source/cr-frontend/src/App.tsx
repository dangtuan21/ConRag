import { useEffect, useState } from "react";
import { api, ApiError, type User } from "./api";
import Login from "./components/Login";
import Chat from "./components/Chat";

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [checking, setChecking] = useState(true);

  useEffect(() => {
    api
      .me()
      .then(setUser)
      .catch((err) => {
        if (!(err instanceof ApiError && err.status === 401)) console.error(err);
      })
      .finally(() => setChecking(false));
  }, []);

  if (checking) return <div className="splash">ConRAG</div>;
  if (!user) return <Login onSignedIn={setUser} />;
  return (
    <Chat
      user={user}
      onSignOut={async () => {
        await api.logout().catch(() => undefined);
        setUser(null);
      }}
      onSessionExpired={() => setUser(null)}
    />
  );
}
