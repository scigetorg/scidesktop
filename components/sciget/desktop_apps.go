// Built into the pinned sciget so the application browser uses exactly the
// TUI's catalog precedence, architecture/GPU checks and visible GUI commands.
// "find" only reports whether a tool has a GUI, not how to launch it.
package main

import (
	"encoding/json"
	"strings"

	"github.com/spf13/cobra"
)

type desktopLauncher struct {
	Label string   `json:"label"`
	Args  []string `json:"args"`
}

type desktopApp struct {
	Name        string            `json:"name"`
	Version     string            `json:"version"`
	Catalog     string            `json:"catalog"`
	Categories  []string          `json:"categories"`
	Description string            `json:"description"`
	Launchers   []desktopLauncher `json:"launchers"`
}

func newDesktopAppsCommand() *cobra.Command {
	return &cobra.Command{
		Use:    "app-list",
		Hidden: true,
		Args:   noArgs,
		RunE: func(cmd *cobra.Command, args []string) error {
			containers, err := readContainers("")
			if err != nil {
				return err
			}
			apps := []desktopApp{}
			for _, c := range containers {
				if c.hidden || c.shadowed {
					continue
				}
				description := c.description
				if description == "" {
					description, _ = c.desktopDescription.(string)
				}
				app := desktopApp{c.tool, c.version, c.catalog, c.categories, description, nil}
				for _, e := range c.entries {
					app.Launchers = append(app.Launchers, desktopLauncher{e.label, strings.Fields(e.exec)})
				}
				apps = append(apps, app)
			}
			return json.NewEncoder(cmd.OutOrStdout()).Encode(apps)
		},
	}
}
