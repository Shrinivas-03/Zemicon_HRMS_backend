# frozen_string_literal: true

# Run with the production Rails runner inside the Zemicon Community container.
# This script owns these two categories' permission policies and site defaults.
abort "Run this only on community.zemicon.in" unless GlobalSetting.hostname == "community.zemicon.in"

admin = User.where(admin: true, active: true).where("id > 0").order(:id).first
abort "Create an active community administrator before provisioning" unless admin

def provision_category(admin, name:, slug:, description:, color:, permissions:)
  category = Category.find_by(slug: slug, parent_category_id: nil)
  if category
    abort "Existing category #{slug.inspect} has an unexpected name" unless category.name == name

    expected_permissions = permissions.transform_keys(&:to_s).transform_values do |permission|
      CategoryGroup.permission_types.fetch(permission)
    end
    if category.permissions_params != expected_permissions
      category.set_permissions(permissions)
      category.save!
    end
  else
    category = CategoryCreator.create(
      Guardian.new(admin),
      {
        name: name,
        slug: slug,
        description: description,
        color: color,
        text_color: "FFFFFF",
        permissions: permissions,
      },
    )

    abort category.errors.full_messages.join(", ") unless category.persisted?
  end

  puts "#{name}: /c/#{category.slug}/#{category.id} (#{category.permissions_params})"
  category
end

forum = provision_category(
  admin,
  name: "Forum",
  slug: "forum",
  description: "Ask technical questions and share answers with the Zemicon community.",
  color: "3025A9",
  permissions: { everyone: :readonly, logged_in_users: :full },
)
showcase = provision_category(
  admin,
  name: "Showcase",
  slug: "showcase",
  description: "Proofs of concept, demonstrations, and documentation published by Zemicon. Ask related questions in Forum.",
  color: "7532A2",
  permissions: { everyone: :readonly, staff: :full },
)

SiteSetting.title = "Zemicon Community"
SiteSetting.site_description = "Ask technical questions and explore Zemicon's work."
SiteSetting.login_required = false
SiteSetting.invite_only = false
SiteSetting.must_approve_users = false
SiteSetting.enable_local_logins = true
SiteSetting.enable_local_logins_via_email = true
SiteSetting.allow_new_registrations = true
SiteSetting.default_composer_category = forum.id
SiteSetting.default_navigation_menu_categories = [forum.id, showcase.id].join("|")

puts "Public reads and email registration enabled. Verify activation mail before launch."
